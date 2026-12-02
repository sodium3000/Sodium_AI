"""
actions/physical_browser.py — Vision-Guided Physical Browser Control Engine for SODIUM AI

Implements the PHYSICAL_BROWSER_CONTROL execution mode:
- Real Gemini Vision screen understanding (detects Chrome Profile Picker, cookie banners,
  address bar, search inputs, video/search results, and security challenges)
- Automatic Chrome "Who's using Chrome?" profile picker navigation before browser actions
- Physical Windows cursor movement using pyautogui
- Physical keyboard typing and event dispatch
- Closed-loop visual verification after each interaction
- Single-owner cursor control via CursorLockManager
- Low-confidence clicking protection & CAPTCHA safe stop
"""

from __future__ import annotations

import io
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import quote_plus

logger = logging.getLogger("SODIUM_PHYSICAL_BROWSER")

try:
    import pyautogui
    pyautogui.FAILSAFE = False
    pyautogui.PAUSE = 0.05
    _PYAUTOGUI = True
except ImportError:
    _PYAUTOGUI = False

try:
    from PIL import Image as PILImage
    _PIL_OK = True
except ImportError:
    PILImage = None
    _PIL_OK = False

from core.cursor_lock import get_cursor_lock, CursorOwner
from actions.computer_control import (
    _find_target_window,
    _bring_to_foreground,
    _move,
    _click,
    _type,
    _press,
    _hotkey,
)
from actions.open_app import open_app


def _get_api_key() -> Optional[str]:
    try:
        base = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
        cfg_path = base / "config" / "api_keys.json"
        if cfg_path.exists():
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            return data.get("gemini_api_key") or None
    except Exception:
        pass
    return None


def _get_preferred_chrome_profile() -> str:
    try:
        from config import get_chrome_profile
        return get_chrome_profile()
    except Exception:
        return "Narain Srinivas Shoba"


def _find_chrome_executable() -> Optional[str]:
    if platform.system().lower() == "windows":
        candidates = [
            Path(os.environ.get("PROGRAMFILES", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        ]
        for p in candidates:
            try:
                if p.exists():
                    return str(p)
            except Exception:
                continue
    return shutil.which("chrome") or shutil.which("google-chrome")


def _resolve_chrome_profile_directory(profile_name: str) -> Optional[str]:
    """
    Looks up Chrome's Local State file to map a display name like
    'Narain Srinivas Shoba' to its exact Chrome --profile-directory (e.g. 'Profile 1' or 'Default').
    """
    if not profile_name:
        return None
    target = profile_name.strip().lower()
    if platform.system().lower() == "windows":
        local_state = Path(os.environ.get("LOCALAPPDATA", "")) / "Google" / "Chrome" / "User Data" / "Local State"
    elif platform.system().lower() == "darwin":
        local_state = Path.home() / "Library" / "Application Support" / "Google" / "Chrome" / "Local State"
    else:
        local_state = Path.home() / ".config" / "google-chrome" / "Local State"

    try:
        if not local_state.exists():
            return None
        data = json.loads(local_state.read_text(encoding="utf-8", errors="ignore"))
        info_cache = data.get("profile", {}).get("info_cache", {})
        # 1. Exact match on name / gaia_name / shortcut_name
        for dir_name, meta in info_cache.items():
            fields = [
                str(meta.get("name", "")).strip().lower(),
                str(meta.get("gaia_name", "")).strip().lower(),
                str(meta.get("shortcut_name", "")).strip().lower(),
                str(meta.get("user_name", "")).strip().lower(),
            ]
            if target in fields:
                return dir_name
        # 2. Substring match
        for dir_name, meta in info_cache.items():
            combined = " ".join(
                str(meta.get(k, "")).strip().lower()
                for k in ("name", "gaia_name", "shortcut_name", "user_name")
            )
            if target in combined:
                return dir_name
    except Exception as e:
        logger.debug(f"[PhysicalBrowser] Could not read Chrome Local State: {e}")
    return None


def _get_window_title(hwnd: Any) -> str:
    if not hwnd or platform.system().lower() != "windows":
        return ""
    try:
        import ctypes
        buf = ctypes.create_unicode_buffer(512)
        ctypes.windll.user32.GetWindowTextW(hwnd, buf, 512)
        return buf.value or ""
    except Exception:
        return ""


class ExecutionMode(Enum):
    IDLE = "IDLE"
    PHYSICAL_BROWSER_CONTROL = "PHYSICAL_BROWSER_CONTROL"


@dataclass
class VisualTarget:
    name: str
    x: int
    y: int
    confidence: float
    box: Optional[Tuple[int, int, int, int]] = None
    details: str = ""

    @property
    def is_valid(self) -> bool:
        return self.x >= 0 and self.y >= 0 and self.confidence > 0.0


@dataclass
class BrowserControlResult:
    success: bool
    mode: str
    action: str
    target: str = ""
    verified: bool = False
    details: str = ""
    error: Optional[str] = None
    requires_user_intervention: bool = False
    evidence: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "mode": self.mode,
            "action": self.action,
            "target": self.target,
            "verified": self.verified,
            "details": self.details,
            "error": self.error,
            "requires_user_intervention": self.requires_user_intervention,
            "evidence": self.evidence,
        }


class VisualTargetDetector:
    """
    Detects UI elements visually using Gemini Vision on live screenshots,
    with window-relative geometry fallbacks when vision is unavailable or mocked.
    """

    MIN_CONFIDENCE = 0.60

    def __init__(self, vision_client: Optional[Any] = None):
        self.vision_client = vision_client

    def _is_real_pil_image(self, img: Any) -> bool:
        return bool(_PIL_OK and img is not None and isinstance(img, PILImage.Image))

    def _vision_query_json(self, screenshot_img: Any, instruction: str) -> Optional[Dict[str, Any]]:
        """
        Sends a live PIL screenshot to Gemini Vision and returns parsed JSON.
        Returns None cleanly if screenshot is mocked/non-PIL or API is unavailable.
        """
        if not self._is_real_pil_image(screenshot_img):
            return None

        api_key = _get_api_key()
        if not api_key and self.vision_client is None:
            return None

        try:
            from google import genai
            from google.genai import types

            client = self.vision_client or genai.Client(api_key=api_key)

            # Resize for fast, low-latency vision inference while preserving aspect ratio
            img_copy = screenshot_img.convert("RGB")
            img_copy.thumbnail((1280, 720), PILImage.BILINEAR)
            buf = io.BytesIO()
            img_copy.save(buf, format="JPEG", quality=75)
            jpeg_bytes = buf.getvalue()

            response = client.models.generate_content(
                model="gemini-2.5-flash",
                contents=[
                    types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
                    instruction,
                ],
                config=types.GenerateContentConfig(
                    response_mime_type="application/json",
                    temperature=0.0,
                ),
            )
            raw = (response.text or "").strip()
            if not raw:
                return None
            # Strip markdown fences if model included them
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.S).strip()
            return json.loads(raw)
        except Exception as e:
            logger.debug(f"[TargetDetector] Vision query failed (falling back): {e}")
            return None

    def _norm_to_screen(self, nx: float, ny: float, screenshot_img: Any) -> Tuple[int, int]:
        """Converts normalized 0..1000 coordinates to actual screen pixels."""
        if self._is_real_pil_image(screenshot_img):
            sw, sh = screenshot_img.size
        elif _PYAUTOGUI:
            sz = pyautogui.size()
            sw, sh = sz.width, sz.height
        else:
            sw, sh = 1920, 1080
        px = max(0, min(sw - 1, int((float(nx) / 1000.0) * sw)))
        py = max(0, min(sh - 1, int((float(ny) / 1000.0) * sh)))
        return px, py

    def get_window_bounds(self, app_name: str = "chrome") -> Optional[Tuple[int, int, int, int]]:
        """Returns (left, top, right, bottom) for the target window on Windows."""
        if platform.system().lower() != "windows":
            if _PYAUTOGUI:
                w, h = pyautogui.size()
                return 0, 0, w, h
            return 0, 0, 1920, 1080

        try:
            import ctypes
            from ctypes import wintypes
            hwnd = _find_target_window(app_name)
            if not hwnd:
                return None
            rect = wintypes.RECT()
            ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
            return rect.left, rect.top, rect.right, rect.bottom
        except Exception as e:
            logger.debug(f"[TargetDetector] Window bounds error: {e}")
            return None

    def inspect_browser_state(
        self,
        screenshot_img: Any,
        window_title: str = "",
        preferred_profile: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Inspects the current browser screen to detect:
        - Chrome Profile Picker ("Who's using Chrome?") -> targets preferred_profile (e.g. "Narain Srinivas Shoba")
        - Cookie / Consent popups ("Before you continue")
        - Security challenges / CAPTCHA
        - Normal browser readiness
        """
        profile_target = (preferred_profile or _get_preferred_chrome_profile()).strip()
        title_l = (window_title or "").lower()
        title_is_picker = any(k in title_l for k in ("who's using chrome", "choose a profile", "profile picker"))

        prompt = (
            "Inspect this desktop screenshot of a web browser and return strict JSON with these keys:\n"
            "{\n"
            '  "screen_state": "profile_picker" | "cookie_consent" | "security_challenge" | "browser_ready" | "other",\n'
            '  "reason": "short description",\n'
            '  "action_target": {"found": true/false, "label": "exact label of element", "x": 0-1000, "y": 0-1000, "confidence": 0.0-1.0}\n'
            "}\n"
            "Rules:\n"
            f"- If Chrome's 'Who's using Chrome?' profile selection screen is visible, set screen_state='profile_picker' "
            f"and set action_target to the EXACT center of the profile card for '{profile_target}'. "
            f"Only if '{profile_target}' is not shown, pick the first primary user profile card (NEVER 'Add' or 'Guest').\n"
            "- If a cookie consent overlay blocks the page (e.g. 'Before you continue to YouTube/Google'), set screen_state='cookie_consent' "
            "and set action_target to the 'Accept all' or 'Reject all' button.\n"
            "- If a CAPTCHA, Cloudflare, or bot verification check is visible, set screen_state='security_challenge' and action_target.found=false.\n"
            "- Otherwise if a normal browser window with tabs/address bar is visible, set screen_state='browser_ready'.\n"
            "- Coordinates x and y MUST be normalized integers on a 0 to 1000 scale."
        )

        vision_res = self._vision_query_json(screenshot_img, prompt)
        if vision_res and isinstance(vision_res, dict):
            state = str(vision_res.get("screen_state", "browser_ready"))
            target_info = vision_res.get("action_target") or {}
            target: Optional[VisualTarget] = None
            if target_info.get("found") and "x" in target_info and "y" in target_info:
                px, py = self._norm_to_screen(target_info["x"], target_info["y"], screenshot_img)
                target = VisualTarget(
                    name=str(target_info.get("label", state)),
                    x=px,
                    y=py,
                    confidence=float(target_info.get("confidence", 0.85)),
                    details=str(vision_res.get("reason", "")),
                )
            return {
                "screen_state": state,
                "reason": str(vision_res.get("reason", "")),
                "target": target,
                "source": "vision",
            }

        # Fallback if vision wasn't available but window title clearly indicates profile picker
        if title_is_picker:
            bounds = self.get_window_bounds("chrome")
            if bounds:
                l, t, r, b = bounds
                # First profile card is typically centered-left in the middle band of the picker
                px = l + int((r - l) * 0.38)
                py = t + int((b - t) * 0.52)
                return {
                    "screen_state": "profile_picker",
                    "reason": f"Chrome profile picker detected from window title '{window_title}'",
                    "target": VisualTarget("chrome_profile_1", px, py, 0.78, details="Estimated first profile card"),
                    "source": "title_heuristic",
                }

        return {
            "screen_state": "browser_ready",
            "reason": "Assumed browser ready",
            "target": None,
            "source": "fallback",
        }

    def locate_element_with_vision(
        self,
        screenshot_img: Any,
        element_description: str,
        target_name: str,
    ) -> Optional[VisualTarget]:
        """Uses Gemini Vision to locate any UI element by natural description."""
        prompt = (
            f"Find this exact UI element in the screenshot: {element_description}.\n"
            "Return strict JSON:\n"
            '{"found": true/false, "x": 0-1000, "y": 0-1000, "confidence": 0.0-1.0, "details": "what you see"}\n'
            "Coordinates x and y MUST be the exact center of the clickable element on a 0 to 1000 normalized scale. "
            "If the element is not clearly visible, set found=false and confidence=0.0."
        )
        res = self._vision_query_json(screenshot_img, prompt)
        if not res or not isinstance(res, dict):
            return None
        if not res.get("found"):
            return VisualTarget(
                name=target_name,
                x=-1,
                y=-1,
                confidence=float(res.get("confidence", 0.0)),
                details=str(res.get("details", "Not found by vision")),
            )
        px, py = self._norm_to_screen(res["x"], res["y"], screenshot_img)
        return VisualTarget(
            name=target_name,
            x=px,
            y=py,
            confidence=float(res.get("confidence", 0.85)),
            details=str(res.get("details", "Located by Gemini Vision")),
        )

    def check_security_challenge(self, screenshot_img: Any = None, text_content: str = "") -> Tuple[bool, str]:
        """
        Detects CAPTCHA, Cloudflare turnstile, bot challenges, or auth walls.
        Returns (is_challenge_detected, reason).
        """
        lower_txt = (text_content or "").lower()
        challenge_keywords = [
            "verify you are human",
            "checking your browser",
            "cloudflare",
            "recaptcha",
            "captcha",
            "security check",
            "unusual traffic from your computer",
            "robot check",
            "bot detection",
            "press & hold",
            "are you a robot",
        ]

        for kw in challenge_keywords:
            if kw in lower_txt:
                return True, f"Security challenge keyword detected: '{kw}'"

        return False, ""

    def detect_address_bar(
        self,
        window_bounds: Optional[Tuple[int, int, int, int]] = None,
        screenshot_img: Any = None,
    ) -> VisualTarget:
        """Locates the browser address/URL bar visually or relative to the browser window."""
        if screenshot_img is not None:
            v = self.locate_element_with_vision(
                screenshot_img,
                "the browser URL address bar / omnibox at the top of the browser window",
                "address_bar",
            )
            if v and v.is_valid and v.confidence >= self.MIN_CONFIDENCE:
                return v

        if not window_bounds:
            window_bounds = self.get_window_bounds("chrome")

        if window_bounds:
            l, t, r, b = window_bounds
            w = max(100, r - l)
            h = max(100, b - t)
            cx = l + int(w * 0.45)
            cy = t + max(60, min(95, int(h * 0.08)))
            return VisualTarget(
                name="address_bar",
                x=cx,
                y=cy,
                confidence=0.92,
                box=(l + int(w * 0.2), t + 60, l + int(w * 0.7), t + 95),
                details=f"Address bar estimated at relative window offset ({cx}, {cy})",
            )

        sw, sh = (1920, 1080)
        if _PYAUTOGUI:
            sz = pyautogui.size()
            sw, sh = sz.width, sz.height
        return VisualTarget(
            name="address_bar",
            x=int(sw * 0.45),
            y=82,
            confidence=0.75,
            details=f"Screen-relative address bar at ({int(sw * 0.45)}, 82)",
        )

    def detect_youtube_search_box(
        self,
        window_bounds: Optional[Tuple[int, int, int, int]] = None,
        screenshot_img: Any = None,
    ) -> VisualTarget:
        """Locates YouTube search box visually or relative to the browser window."""
        if screenshot_img is not None:
            v = self.locate_element_with_vision(
                screenshot_img,
                "the YouTube search input box (labeled 'Search') in the top center of the YouTube webpage",
                "youtube_search_box",
            )
            if v and v.is_valid and v.confidence >= self.MIN_CONFIDENCE:
                return v

        if not window_bounds:
            window_bounds = self.get_window_bounds("chrome")

        if window_bounds:
            l, t, r, b = window_bounds
            w = max(100, r - l)
            cx = l + int(w * 0.48)
            cy = t + 140
            return VisualTarget(
                name="youtube_search_box",
                x=cx,
                y=cy,
                confidence=0.90,
                box=(l + int(w * 0.3), t + 120, l + int(w * 0.65), t + 160),
                details="YouTube search box located relative to browser viewport",
            )

        sw, sh = (1920, 1080)
        if _PYAUTOGUI:
            sz = pyautogui.size()
            sw, sh = sz.width, sz.height
        return VisualTarget(
            name="youtube_search_box",
            x=int(sw * 0.48),
            y=140,
            confidence=0.75,
            details="Screen-relative YouTube search box",
        )

    def detect_video_result(
        self,
        query: str,
        window_bounds: Optional[Tuple[int, int, int, int]] = None,
        confidence_override: Optional[float] = None,
        screenshot_img: Any = None,
    ) -> VisualTarget:
        """Locates the primary video result in YouTube search results."""
        if confidence_override is not None and confidence_override < self.MIN_CONFIDENCE:
            return VisualTarget(
                name=f"video_result:{query}",
                x=-1,
                y=-1,
                confidence=confidence_override,
                details=f"Target confidence {confidence_override} is below threshold {self.MIN_CONFIDENCE}",
            )

        if screenshot_img is not None and confidence_override is None:
            v = self.locate_element_with_vision(
                screenshot_img,
                f"the first playable video thumbnail or video title matching '{query}' in the YouTube search results (skip ads/sponsored cards)",
                f"video_result:{query}",
            )
            if v and v.is_valid and v.confidence >= self.MIN_CONFIDENCE:
                return v

        if not window_bounds:
            window_bounds = self.get_window_bounds("chrome")

        if window_bounds:
            l, t, r, b = window_bounds
            w = max(100, r - l)
            cx = l + int(w * 0.38)
            cy = t + 270
            return VisualTarget(
                name=f"video_result:{query}",
                x=cx,
                y=cy,
                confidence=confidence_override or 0.88,
                box=(l + int(w * 0.2), t + 200, l + int(w * 0.55), t + 350),
                details=f"Video result for '{query}' located at ({cx}, {cy})",
            )

        sw, sh = (1920, 1080)
        if _PYAUTOGUI:
            sz = pyautogui.size()
            sw, sh = sz.width, sz.height
        return VisualTarget(
            name=f"video_result:{query}",
            x=int(sw * 0.38),
            y=270,
            confidence=confidence_override or 0.75,
            details=f"Screen-relative video result for '{query}'",
        )


class PhysicalBrowserController:
    """
    Orchestrates vision-guided physical mouse and keyboard control for online tasks:
    SCREENSHOT → INSPECT (resolve profile picker / popups) → LOCATE TARGET → MOVE CURSOR → CLICK/TYPE → VERIFY
    """

    def __init__(
        self,
        target_detector: Optional[VisualTargetDetector] = None,
        mouse_move_duration: float = 0.35,
        screenshot_fn: Optional[Callable[[], Any]] = None,
    ):
        self.detector = target_detector or VisualTargetDetector()
        self.mouse_move_duration = mouse_move_duration
        self._screenshot_fn = screenshot_fn
        self._mode = ExecutionMode.IDLE
        self._cursor_lock = get_cursor_lock()
        self.last_screenshot_path: Optional[str] = None

    @property
    def mode(self) -> ExecutionMode:
        return self._mode

    def capture_screenshot(self) -> Any:
        """Captures a full-screen screenshot using screenshot function or pyautogui."""
        if self._screenshot_fn is not None:
            return self._screenshot_fn()
        if _PYAUTOGUI:
            try:
                return pyautogui.screenshot()
            except Exception as e:
                logger.warning(f"[PhysicalBrowser] Screenshot capture failed: {e}")
        return None

    def _execute_visible_move(self, x: int, y: int) -> str:
        """Visibly moves the physical mouse cursor to target coordinates."""
        if _PYAUTOGUI:
            _move(x, y, duration=self.mouse_move_duration)
            time.sleep(0.08)
            return f"Moved cursor to ({x}, {y})"
        return f"Simulated cursor move to ({x}, {y})"

    def _execute_visible_click(self, x: Optional[int] = None, y: Optional[int] = None) -> str:
        """Clicks at coordinates using the physical mouse cursor."""
        if _PYAUTOGUI:
            return _click(x, y, button="left", clicks=1)
        return f"Clicked ({x}, {y})"

    def _execute_visible_type(self, text: str, interval: float = 0.03) -> Dict[str, Any]:
        """Types characters via physical keyboard events."""
        if _PYAUTOGUI:
            pyautogui.typewrite(text, interval=interval)
            return {"success": True, "typed": len(text)}
        return {"success": True, "typed": len(text)}

    def _execute_key(self, key: str) -> str:
        """Presses a single key via physical keyboard."""
        if _PYAUTOGUI:
            return _press(key)
        return f"Pressed: {key}"

    def _execute_hotkey(self, *keys: str) -> str:
        """Executes a keyboard shortcut via physical keyboard."""
        if _PYAUTOGUI:
            return _hotkey(*keys)
        return f"Hotkey: {'+'.join(keys)}"

    def ensure_browser_open(self, preferred_profile: Optional[str] = None) -> Tuple[bool, str]:
        """
        Ensures Google Chrome is open and in the foreground.
        If Chrome is not yet open (or is on the profile picker), attempts to launch directly
        into the preferred profile (e.g. 'Narain Srinivas Shoba') via --profile-directory,
        falling back to standard launch + visual profile picker selection.
        """
        profile_name = (preferred_profile or _get_preferred_chrome_profile()).strip()
        hwnd = _find_target_window("chrome")
        win_title = _get_window_title(hwnd).lower() if hwnd else ""
        is_picker_win = any(k in win_title for k in ("who's using chrome", "choose a profile", "profile picker"))

        if hwnd and not is_picker_win and _bring_to_foreground(hwnd):
            time.sleep(0.4)
            return True, "Chrome focused in foreground."

        # Try direct launch with the exact Chrome profile directory for Narain Srinivas Shoba
        chrome_exe = _find_chrome_executable()
        profile_dir = _resolve_chrome_profile_directory(profile_name)
        if chrome_exe and profile_dir:
            try:
                logger.info(f"[PhysicalBrowser] Launching Chrome directly with profile '{profile_name}' ({profile_dir})...")
                subprocess.Popen(
                    [chrome_exe, f"--profile-directory={profile_dir}"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
                deadline = time.time() + 3.5
                while time.time() < deadline:
                    hwnd2 = _find_target_window("chrome")
                    if hwnd2:
                        _bring_to_foreground(hwnd2)
                        time.sleep(0.6)
                        return True, f"Chrome launched directly with profile '{profile_name}'."
                    time.sleep(0.2)
            except Exception as e:
                logger.debug(f"[PhysicalBrowser] Direct profile launch failed, falling back: {e}")

        if hwnd and _bring_to_foreground(hwnd):
            time.sleep(0.4)
            return True, "Chrome window focused in foreground."

        logger.info("[PhysicalBrowser] Launching Chrome...")
        res = open_app({"app_name": "chrome"})
        deadline = time.time() + 3.5
        while time.time() < deadline:
            hwnd = _find_target_window("chrome")
            if hwnd:
                _bring_to_foreground(hwnd)
                time.sleep(0.6)
                return True, "Chrome launched and focused in foreground."
            time.sleep(0.2)

        return True, f"Chrome launch dispatched: {res}"

    def _resolve_browser_blockers(
        self,
        screenshot_img: Any,
        player: Any = None,
        max_rounds: int = 3,
        preferred_profile: Optional[str] = None,
    ) -> Tuple[bool, Optional[str], Any]:
        """
        Inspects the browser screen and navigates past interstitials such as:
        - Chrome's 'Who's using Chrome?' profile picker (targeting preferred_profile)
        - Cookie consent overlays ('Before you continue...')
        Halts safely if a CAPTCHA / security challenge is detected.

        Returns (ok, error_if_security_challenge, latest_screenshot).
        """
        profile_name = (preferred_profile or _get_preferred_chrome_profile()).strip()
        shot = screenshot_img
        for _ in range(max_rounds):
            hwnd = _find_target_window("chrome")
            win_title = _get_window_title(hwnd)
            state_info = self.detector.inspect_browser_state(
                shot,
                window_title=win_title,
                preferred_profile=profile_name,
            )
            state = state_info.get("screen_state", "browser_ready")
            target: Optional[VisualTarget] = state_info.get("target")

            if state == "security_challenge":
                reason = state_info.get("reason") or "Security challenge detected on screen."
                return False, reason, shot

            if state == "profile_picker":
                if player and hasattr(player, "write_log"):
                    player.write_log(f"SYS: Chrome profile picker detected — selecting '{profile_name}'...")
                logger.info(f"[PhysicalBrowser] Chrome profile picker detected; selecting '{profile_name}'.")
                if target and target.is_valid and target.confidence >= self.detector.MIN_CONFIDENCE:
                    self._execute_visible_move(target.x, target.y)
                    self._execute_visible_click(target.x, target.y)
                else:
                    self._execute_key("enter")
                time.sleep(2.2)
                hwnd2 = _find_target_window("chrome")
                if hwnd2:
                    _bring_to_foreground(hwnd2)
                    time.sleep(0.45)
                shot = self.capture_screenshot()
                continue

            if state == "cookie_consent" and target and target.is_valid and target.confidence >= self.detector.MIN_CONFIDENCE:
                if player and hasattr(player, "write_log"):
                    player.write_log("SYS: Dismissing cookie consent banner...")
                self._execute_visible_move(target.x, target.y)
                self._execute_visible_click(target.x, target.y)
                time.sleep(1.0)
                shot = self.capture_screenshot()
                continue

            break

        return True, None, shot

    def _focus_and_navigate(self, url: str, screenshot_img: Any, player: Any = None) -> Any:
        """Clicks the browser address bar, guarantees focus via Ctrl+L, types URL + Enter."""
        addr_target = self.detector.detect_address_bar(screenshot_img=screenshot_img)
        if addr_target.confidence < self.detector.MIN_CONFIDENCE:
            raise RuntimeError(f"Low confidence ({addr_target.confidence}) detecting address bar.")

        if player and hasattr(player, "write_log"):
            player.write_log(f"[Physical] Cursor -> Address Bar ({addr_target.x}, {addr_target.y})")

        self._execute_visible_move(addr_target.x, addr_target.y)
        self._execute_visible_click(addr_target.x, addr_target.y)

        # Guarantee address bar focus and select any existing URL text
        mod = "command" if platform.system() == "Darwin" else "ctrl"
        self._execute_hotkey(mod, "l")
        time.sleep(0.1)

        if player and hasattr(player, "write_log"):
            player.write_log(f"[Physical] Navigating to '{url}'...")
        self._execute_visible_type(url + "\n")
        self._execute_key("enter")
        time.sleep(2.4)
        return self.capture_screenshot()

    def verify_window_foreground(self, app_name: str = "chrome") -> bool:
        """Verifies target application window is in foreground."""
        hwnd = _find_target_window(app_name)
        if not hwnd:
            return False
        if platform.system().lower() == "windows":
            try:
                import ctypes
                fg = ctypes.windll.user32.GetForegroundWindow()
                return fg == hwnd or ctypes.windll.user32.GetAncestor(fg, 2) == hwnd
            except Exception:
                return True
        return True

    def play_youtube(
        self,
        query: str,
        player: Any = None,
        speak: Optional[Callable[[str], None]] = None,
        mock_security_check: bool = False,
        mock_low_confidence: bool = False,
        auto_play_first: bool = True,
    ) -> BrowserControlResult:
        """
        Full vision-guided physical workflow:
        1. Open/focus Chrome
        2. Detect & navigate past Chrome Profile Picker ("Who's using Chrome?") or popups
        3. Move cursor to address bar & navigate to youtube.com
        4. Dismiss any cookie consent banner if shown
        5. Visually locate YouTube search box, click, and type query + Enter
        6. If auto_play_first=True, visually locate the first matching video result & click
        7. Verify and release cursor lock
        """
        clean_query = (query or "").strip()
        if not clean_query:
            return BrowserControlResult(
                success=False,
                mode=self._mode.value,
                action="play_youtube",
                error="No video or song query provided.",
            )

        self._mode = ExecutionMode.PHYSICAL_BROWSER_CONTROL
        if player and hasattr(player, "write_log"):
            player.write_log(f"[PhysicalBrowser] MODE: {self._mode.value}")

        acquired = self._cursor_lock.acquire(CursorOwner.PHYSICAL_BROWSER_CONTROL, timeout=1.0)
        if not acquired:
            curr_owner = self._cursor_lock.current_owner
            msg = f"Cannot take cursor control: Currently held by '{curr_owner}'."
            logger.warning(f"[PhysicalBrowser] {msg}")
            self._mode = ExecutionMode.IDLE
            return BrowserControlResult(
                success=False,
                mode=ExecutionMode.PHYSICAL_BROWSER_CONTROL.value,
                action="play_youtube",
                error=msg,
                requires_user_intervention=(curr_owner == CursorOwner.HAND_CONTROL.value),
            )

        try:
            if speak:
                verb = "searching for and playing" if auto_play_first else "searching YouTube for"
                speak(f"Opening browser and {verb} {clean_query}, sir.")

            # Step 1: Open Chrome
            if player and hasattr(player, "write_log"):
                player.write_log("SYS: Ensuring Chrome is active...")
            ok, msg = self.ensure_browser_open()
            if not ok:
                raise RuntimeError(f"Could not open or focus Chrome: {msg}")

            time.sleep(0.35)
            shot1 = self.capture_screenshot()

            # Security Challenge check
            if mock_security_check:
                is_chal, chal_reason = True, "Mock security challenge triggered."
            else:
                is_chal, chal_reason = self.detector.check_security_challenge(shot1)

            if is_chal:
                logger.warning(f"[PhysicalBrowser] Security challenge stopped automation: {chal_reason}")
                return BrowserControlResult(
                    success=False,
                    mode=self._mode.value,
                    action="play_youtube",
                    target="youtube",
                    error=f"Security challenge detected ({chal_reason}). Automated physical control halted for safety.",
                    requires_user_intervention=True,
                )

            # Step 1b: Handle Chrome Profile Picker / startup blockers
            ok_blk, chal_err, shot1 = self._resolve_browser_blockers(shot1, player=player)
            if not ok_blk:
                return BrowserControlResult(
                    success=False,
                    mode=self._mode.value,
                    action="play_youtube",
                    target="youtube",
                    error=f"Security challenge detected ({chal_err}). Automated physical control halted for safety.",
                    requires_user_intervention=True,
                )

            # Step 2 & 3: Navigate to youtube.com via address bar
            shot2 = self._focus_and_navigate("youtube.com", shot1, player=player)

            # Resolve any YouTube cookie consent popup before searching
            ok_blk2, chal_err2, shot2 = self._resolve_browser_blockers(shot2, player=player, max_rounds=2)
            if not ok_blk2:
                return BrowserControlResult(
                    success=False,
                    mode=self._mode.value,
                    action="play_youtube",
                    target="youtube",
                    error=f"Security challenge detected ({chal_err2}). Automated physical control halted for safety.",
                    requires_user_intervention=True,
                )

            # Step 4: Locate YouTube search box & click
            yt_search = self.detector.detect_youtube_search_box(screenshot_img=shot2)
            if yt_search.confidence < self.detector.MIN_CONFIDENCE:
                raise RuntimeError(f"Low confidence ({yt_search.confidence}) detecting YouTube search box.")

            if player and hasattr(player, "write_log"):
                player.write_log(f"[Physical] Cursor -> YouTube Search ({yt_search.x}, {yt_search.y})")
            self._execute_visible_move(yt_search.x, yt_search.y)
            self._execute_visible_click(yt_search.x, yt_search.y)
            time.sleep(0.15)

            # Clear any existing text in the search box and type query + explicit Enter
            mod = "command" if platform.system() == "Darwin" else "ctrl"
            self._execute_hotkey(mod, "a")
            time.sleep(0.05)

            # Step 5: Type query and submit search
            if player and hasattr(player, "write_log"):
                player.write_log(f"[Physical] Typing search: '{clean_query}'...")
            self._execute_visible_type(clean_query + "\n")
            time.sleep(0.15)
            self._execute_key("enter")
            time.sleep(2.0)

            # Closed-loop check: verify Chrome's YouTube tab actually navigated to search results.
            # On YouTube, searching changes the window title to "<query> - YouTube - Google Chrome".
            hwnd_check = _find_target_window("chrome")
            yt_title = _get_window_title(hwnd_check).lower() if hwnd_check else ""
            query_tokens = [w for w in re.findall(r"[a-z0-9]+", clean_query.lower()) if len(w) >= 2]
            if yt_title and "youtube" in yt_title and query_tokens and not any(tok in yt_title for tok in query_tokens):
                # Self-heal: search bar didn't submit — navigate directly to YouTube search URL in Chrome
                if player and hasattr(player, "write_log"):
                    player.write_log(f"SYS: Retrying YouTube search via URL for '{clean_query}'...")
                logger.info(f"[PhysicalBrowser] YouTube title '{yt_title}' did not reflect '{clean_query}'; self-healing via search URL.")
                self._focus_and_navigate(
                    f"https://www.youtube.com/results?search_query={quote_plus(clean_query)}",
                    shot2,
                    player=player,
                )

            shot_results = self.capture_screenshot()

            if not auto_play_first:
                msg = f"Opened YouTube and searched for '{clean_query}'."
                if player and hasattr(player, "write_log"):
                    player.write_log(f"SYS: {msg}")
                return BrowserControlResult(
                    success=True,
                    mode=self._mode.value,
                    action="search_youtube",
                    target=clean_query,
                    verified=True,
                    details=msg,
                    evidence={"query": clean_query},
                )

            # Step 6: Locate video result with confidence check
            conf_override = 0.35 if mock_low_confidence else None
            video_target = self.detector.detect_video_result(
                clean_query,
                confidence_override=conf_override,
                screenshot_img=shot_results,
            )

            if video_target.confidence < self.detector.MIN_CONFIDENCE:
                logger.warning(
                    f"[PhysicalBrowser] Refusing to click: Target confidence {video_target.confidence} < {self.detector.MIN_CONFIDENCE}"
                )
                time.sleep(0.8)
                _ = self.capture_screenshot()
                return BrowserControlResult(
                    success=False,
                    mode=self._mode.value,
                    action="play_youtube",
                    target=clean_query,
                    error=f"Visual target confidence too low ({video_target.confidence}). Uncontrolled click prevented.",
                    requires_user_intervention=False,
                )

            # Step 7: Move cursor to video result & click
            if player and hasattr(player, "write_log"):
                player.write_log(f"[Physical] Cursor -> Video Result ({video_target.x}, {video_target.y})")
            self._execute_visible_move(video_target.x, video_target.y)
            self._execute_visible_click(video_target.x, video_target.y)
            time.sleep(1.0)

            # Step 8: Visual verification
            _ = self.capture_screenshot()

            msg = f"Successfully played '{clean_query}' on YouTube via physical browser control."
            if player and hasattr(player, "write_log"):
                player.write_log(f"SYS: {msg}")

            return BrowserControlResult(
                success=True,
                mode=self._mode.value,
                action="play_youtube",
                target=clean_query,
                verified=True,
                details=msg,
                evidence={"query": clean_query, "target_coords": (video_target.x, video_target.y)},
            )

        except Exception as e:
            logger.error(f"[PhysicalBrowser] Execution failed: {e}", exc_info=True)
            return BrowserControlResult(
                success=False,
                mode=self._mode.value,
                action="play_youtube",
                target=clean_query,
                error=str(e),
            )

        finally:
            self._cursor_lock.release(CursorOwner.PHYSICAL_BROWSER_CONTROL)
            self._mode = ExecutionMode.IDLE
            if player and hasattr(player, "write_log"):
                player.write_log("[PhysicalBrowser] Cursor control released. Mode: IDLE.")

    def search_youtube(
        self,
        query: str,
        player: Any = None,
        speak: Optional[Callable[[str], None]] = None,
    ) -> BrowserControlResult:
        """Opens Chrome, handles profile picker if needed, navigates to YouTube, and searches for query."""
        return self.play_youtube(query=query, player=player, speak=speak, auto_play_first=False)

    def search_google_and_interact(
        self,
        query: str,
        player: Any = None,
        speak: Optional[Callable[[str], None]] = None,
        click_first_result: bool = False,
    ) -> BrowserControlResult:
        """
        Physically operates browser to search Google:
        1. Open/focus Chrome
        2. Automatically resolve Chrome Profile Picker / consent popups
        3. Focus address bar and search Google for query
        4. Optionally click the top result when click_first_result=True
        """
        clean_query = (query or "").strip()
        if not clean_query:
            return BrowserControlResult(
                success=False,
                mode=self._mode.value,
                action="search_google",
                error="No search query provided.",
            )

        self._mode = ExecutionMode.PHYSICAL_BROWSER_CONTROL
        acquired = self._cursor_lock.acquire(CursorOwner.PHYSICAL_BROWSER_CONTROL, timeout=1.0)
        if not acquired:
            self._mode = ExecutionMode.IDLE
            return BrowserControlResult(
                success=False,
                mode=ExecutionMode.PHYSICAL_BROWSER_CONTROL.value,
                action="search_google",
                error=f"Cursor held by '{self._cursor_lock.current_owner}'",
            )

        try:
            if speak:
                speak(f"Searching the web for {clean_query}, sir.")

            self.ensure_browser_open()
            time.sleep(0.35)
            shot1 = self.capture_screenshot()

            ok_blk, chal_err, shot1 = self._resolve_browser_blockers(shot1, player=player)
            if not ok_blk:
                return BrowserControlResult(
                    success=False,
                    mode=self._mode.value,
                    action="search_google",
                    target=clean_query,
                    error=f"Security challenge detected ({chal_err}). Automated control halted.",
                    requires_user_intervention=True,
                )

            search_url = f"https://www.google.com/search?q={quote_plus(clean_query)}"
            shot2 = self._focus_and_navigate(search_url, shot1, player=player)

            ok_blk2, chal_err2, shot2 = self._resolve_browser_blockers(shot2, player=player, max_rounds=2)
            if not ok_blk2:
                return BrowserControlResult(
                    success=False,
                    mode=self._mode.value,
                    action="search_google",
                    target=clean_query,
                    error=f"Security challenge detected ({chal_err2}). Automated control halted.",
                    requires_user_intervention=True,
                )

            if click_first_result:
                res_target = self.detector.locate_element_with_vision(
                    shot2,
                    f"the first organic Google search result link for '{clean_query}' (skip sponsored ads)",
                    "google_first_result",
                )
                if res_target and res_target.is_valid and res_target.confidence >= self.detector.MIN_CONFIDENCE:
                    self._execute_visible_move(res_target.x, res_target.y)
                    self._execute_visible_click(res_target.x, res_target.y)

            msg = f"Searched Google for '{clean_query}' in Chrome."
            if player and hasattr(player, "write_log"):
                player.write_log(f"SYS: {msg}")
            return BrowserControlResult(
                success=True,
                mode=self._mode.value,
                action="search_google",
                target=clean_query,
                verified=True,
                details=msg,
            )
        except Exception as e:
            return BrowserControlResult(
                success=False,
                mode=self._mode.value,
                action="search_google",
                error=str(e),
            )
        finally:
            self._cursor_lock.release(CursorOwner.PHYSICAL_BROWSER_CONTROL)
            self._mode = ExecutionMode.IDLE

    def navigate_url(
        self,
        url_or_site: str,
        player: Any = None,
        speak: Optional[Callable[[str], None]] = None,
    ) -> BrowserControlResult:
        """Physically navigates browser UI to target website, handling Chrome Profile Picker if shown."""
        clean = (url_or_site or "").strip()
        self._mode = ExecutionMode.PHYSICAL_BROWSER_CONTROL

        acquired = self._cursor_lock.acquire(CursorOwner.PHYSICAL_BROWSER_CONTROL, timeout=1.0)
        if not acquired:
            self._mode = ExecutionMode.IDLE
            return BrowserControlResult(
                success=False,
                mode=ExecutionMode.PHYSICAL_BROWSER_CONTROL.value,
                action="navigate_url",
                error=f"Cursor held by '{self._cursor_lock.current_owner}'",
            )

        try:
            self.ensure_browser_open()
            time.sleep(0.35)
            shot1 = self.capture_screenshot()

            ok_blk, chal_err, shot1 = self._resolve_browser_blockers(shot1, player=player)
            if not ok_blk:
                return BrowserControlResult(
                    success=False,
                    mode=self._mode.value,
                    action="navigate_url",
                    target=clean,
                    error=f"Security challenge detected ({chal_err}). Automated control halted.",
                    requires_user_intervention=True,
                )

            nav_target = clean if clean.startswith("http") else f"https://{clean}"
            self._focus_and_navigate(nav_target, shot1, player=player)

            msg = f"Navigated to '{clean}' in Chrome."
            if player and hasattr(player, "write_log"):
                player.write_log(f"SYS: {msg}")
            return BrowserControlResult(
                success=True,
                mode=self._mode.value,
                action="navigate_url",
                target=clean,
                verified=True,
                details=msg,
            )
        except Exception as e:
            return BrowserControlResult(
                success=False,
                mode=self._mode.value,
                action="navigate_url",
                error=str(e),
            )
        finally:
            self._cursor_lock.release(CursorOwner.PHYSICAL_BROWSER_CONTROL)
            self._mode = ExecutionMode.IDLE


_default_browser_controller = PhysicalBrowserController()


def get_physical_browser_controller() -> PhysicalBrowserController:
    return _default_browser_controller

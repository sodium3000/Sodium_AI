# actions/computer_control.py
import io
import json
import os
import re
import string
import subprocess
import sys
import time
import random
from pathlib import Path
from typing import Optional, Tuple, Dict, Any, List

try:
    import psutil
    _PSUTIL = True
except ImportError:
    _PSUTIL = False

try:
    import pyautogui
    pyautogui.FAILSAFE = False
    pyautogui.PAUSE    = 0.05
    _PYAUTOGUI = True
except ImportError:
    _PYAUTOGUI = False

try:
    import pyperclip
    _PYPERCLIP = True
except ImportError:
    _PYPERCLIP = False


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


_BASE         = _base_dir()
_CONFIG_PATH  = _BASE / "config" / "api_keys.json"
_MEMORY_PATH  = _BASE / "memory" / "long_term.json"

# State tracking for persistent application targeting across turns
_LAST_TARGET_APP: Optional[str] = None
_LAST_TARGET_HWND: Optional[int] = None


def set_last_target(app_name: str, hwnd: Optional[int] = None) -> None:
    """Records the most recently targeted/opened application."""
    global _LAST_TARGET_APP, _LAST_TARGET_HWND
    if app_name and isinstance(app_name, str):
        _LAST_TARGET_APP = app_name.strip()
    if hwnd is not None:
        _LAST_TARGET_HWND = hwnd


def get_last_target() -> Optional[str]:
    """Returns the name of the most recently targeted application."""
    return _LAST_TARGET_APP


def _load_config() -> dict:
    try:
        return json.loads(_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def _get_os() -> str:
    return _load_config().get("os_system", "windows").lower()


def _get_window_pid(hwnd: int) -> int:
    """Returns the process ID of a given window handle."""
    if _get_os() != "windows" or not hwnd:
        return 0
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd):
            return 0
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value
    except Exception:
        return 0


def _get_window_title(hwnd: int) -> str:
    """Returns the window title string of a window handle."""
    if _get_os() != "windows" or not hwnd:
        return ""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        if not user32.IsWindow(hwnd):
            return ""
        length = user32.GetWindowTextLengthW(hwnd)
        if length > 0:
            buff = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buff, length + 1)
            return buff.value
        return ""
    except Exception:
        return ""


def _is_jarvis_window(hwnd: int) -> bool:
    """Identifies whether an HWND belongs to the SODIUM/JARVIS Python UI process."""
    if not hwnd or _get_os() != "windows":
        return False
    try:
        pid = _get_window_pid(hwnd)
        if pid != 0 and pid == os.getpid():
            return True
        title = _get_window_title(hwnd).lower()
        if (
            "sodium" in title
            or "j.a.r.v.i.s" in title
            or "jarvis" in title
            or "mark xxxix" in title
            or "mark-xxxix" in title
        ):
            return True
        return False
    except Exception:
        return False


def _find_target_window(target_name: str) -> Optional[int]:
    """Locates the main top-level window for a target application or title substring."""
    if not target_name or _get_os() != "windows":
        return None
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        target = target_name.lower().strip()

        alias_map = {
            "notepad": "notepad",
            "calculator": "calc",
            "calc": "calc",
            "word": "winword",
            "powerpoint": "powerpnt",
            "excel": "excel",
            "chrome": "chrome",
            "terminal": "cmd",
            "cmd": "cmd",
            "powershell": "powershell",
            "explorer": "explorer",
            "file explorer": "explorer",
        }
        norm_target = alias_map.get(target, target)
        candidates = []

        def enum_cb(hwnd, lparam):
            if not user32.IsWindowVisible(hwnd):
                return True

            title = _get_window_title(hwnd)
            class_buff = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, class_buff, 256)
            cls_name = class_buff.value
            pid = _get_window_pid(hwnd)

            if pid == os.getpid() or _is_jarvis_window(hwnd):
                return True

            proc_name = ""
            if _PSUTIL and pid:
                try:
                    proc_name = psutil.Process(pid).name().lower()
                except Exception:
                    pass

            title_lower = title.lower()
            cls_lower = cls_name.lower()

            score = 0
            if target in title_lower or norm_target in title_lower:
                score += 15
            if norm_target in proc_name or target in proc_name:
                score += 10
            if target in cls_lower or norm_target in cls_lower:
                score += 8

            if score > 0:
                if len(title) > 0:
                    score += 2
                candidates.append((score, hwnd))
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)

        if candidates:
            candidates.sort(key=lambda x: x[0], reverse=True)
            return candidates[0][1]
    except Exception:
        pass
    return None


def _bring_to_foreground(target_hwnd: int) -> bool:
    """Restores and brings a target window to the foreground cleanly without Alt or ThreadInput hacks."""
    if not target_hwnd or _get_os() != "windows":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32

        if not user32.IsWindow(target_hwnd):
            return False

        user32.AllowSetForegroundWindow(-1)
        user32.ShowWindow(target_hwnd, 9)  # SW_RESTORE
        user32.BringWindowToTop(target_hwnd)
        user32.SetForegroundWindow(target_hwnd)

        if hasattr(user32, "SwitchToThisWindow"):
            user32.SwitchToThisWindow(target_hwnd, True)

        start_t = time.time()
        while time.time() - start_t < 0.25:
            cur_fg = user32.GetForegroundWindow()
            if cur_fg == target_hwnd or user32.GetAncestor(cur_fg, 2) == target_hwnd:
                return True
            time.sleep(0.02)

        cur_fg = user32.GetForegroundWindow()
        return (cur_fg == target_hwnd) or (user32.GetAncestor(cur_fg, 2) == target_hwnd)
    except Exception:
        return False


def _ensure_target_focus(target_hint: Optional[str] = None) -> Tuple[bool, str, Optional[int]]:
    """
    Ensures that keyboard input will be delivered to the intended target window
    and guarantees that input will NEVER be accidentally sent to the JARVIS UI.
    """
    if _get_os() != "windows":
        return True, "Non-Windows OS focus bypass", None

    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    fg_hwnd = user32.GetForegroundWindow()

    target = (target_hint or "").strip()
    if not target and _is_jarvis_window(fg_hwnd):
        target = _LAST_TARGET_APP or ""

    if _is_jarvis_window(fg_hwnd) and not target:
        return False, "Focus blocked: JARVIS command UI is currently active and no target window was specified.", None

    if target:
        target_hwnd = _find_target_window(target)
        if not target_hwnd:
            return False, f"Refusing input: Target window '{target}' not found.", None

        _bring_to_foreground(target_hwnd)
        set_last_target(target, target_hwnd)
        current_fg = user32.GetForegroundWindow()

        def _is_active(h_cur, h_tgt):
            if not h_cur:
                return False
            if h_cur == h_tgt:
                return True
            if user32.GetAncestor(h_cur, 2) == h_tgt:
                return True
            tgt_pid = wintypes.DWORD()
            cur_pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(h_tgt, ctypes.byref(tgt_pid))
            user32.GetWindowThreadProcessId(h_cur, ctypes.byref(cur_pid))
            if tgt_pid.value and cur_pid.value and tgt_pid.value == cur_pid.value:
                return True
            return False

        is_target_fg = _is_active(current_fg, target_hwnd)

        if not is_target_fg and current_fg:
            time.sleep(0.1)
            _bring_to_foreground(target_hwnd)
            current_fg = user32.GetForegroundWindow()
            is_target_fg = _is_active(current_fg, target_hwnd)

        if _is_jarvis_window(current_fg):
            return False, f"Refusing input: Could not transfer focus away from JARVIS UI to '{target}'.", target_hwnd

        if current_fg and not is_target_fg:
            return False, f"Refusing input: Could not verify '{target}' as the active foreground window.", target_hwnd

        return True, f"Target '{target}' focused (HWND {target_hwnd})", target_hwnd

    if _is_jarvis_window(fg_hwnd):
        return False, "Refusing input: Focus is currently on JARVIS UI.", None

    return True, "Active window accepted", fg_hwnd


_SAFE_SCREENSHOT_ROOTS = (
    Path.home(),
)

def _safe_screenshot_path(requested: str | None) -> Path:
    fallback = Path.home() / "Desktop" / "jarvis_screenshot.png"
    if not requested:
        return fallback
    try:
        p = Path(requested).expanduser().resolve()
        for root in _SAFE_SCREENSHOT_ROOTS:
            if p.is_relative_to(root.resolve()):
                p.parent.mkdir(parents=True, exist_ok=True)
                return p
    except Exception:
        pass
    return fallback


def _require_pyautogui():
    if not _PYAUTOGUI:
        raise RuntimeError("PyAutoGUI not installed. Run: pip install pyautogui")


_FIRST_NAMES = [
    "Alex", "Jordan", "Taylor", "Morgan", "Casey", "Riley", "Drew", "Quinn",
    "Avery", "Blake", "Cameron", "Dakota", "Emerson", "Finley", "Harper",
]
_LAST_NAMES = [
    "Smith", "Johnson", "Williams", "Brown", "Jones", "Garcia", "Miller",
    "Davis", "Wilson", "Moore", "Taylor", "Anderson", "Thomas", "Jackson",
]
_DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "proton.me", "mail.com"]


def _random_data(data_type: str) -> str:
    dt = data_type.lower().strip()

    if dt == "first_name":
        return random.choice(_FIRST_NAMES)

    if dt == "last_name":
        return random.choice(_LAST_NAMES)

    if dt == "name":
        return f"{random.choice(_FIRST_NAMES)} {random.choice(_LAST_NAMES)}"

    if dt == "email":
        first = random.choice(_FIRST_NAMES).lower()
        last  = random.choice(_LAST_NAMES).lower()
        num   = random.randint(10, 999)
        return f"{first}.{last}{num}@{random.choice(_DOMAINS)}"

    if dt == "username":
        return f"{random.choice(_FIRST_NAMES).lower()}{random.randint(100, 9999)}"

    if dt == "password":
        chars = string.ascii_letters + string.digits + "!@#$%"
        raw   = (
            random.choice(string.ascii_uppercase)
            + random.choice(string.digits)
            + random.choice("!@#$%")
            + "".join(random.choices(chars, k=9))
        )
        return "".join(random.sample(raw, len(raw)))

    if dt == "phone":
        return f"+1{random.randint(200,999)}{random.randint(1_000_000, 9_999_999)}"

    if dt == "birthday":
        y = random.randint(1980, 2000)
        m = random.randint(1, 12)
        d = random.randint(1, 28)
        return f"{m:02d}/{d:02d}/{y}"

    if dt == "address":
        num    = random.randint(100, 9999)
        street = random.choice(["Main St", "Oak Ave", "Park Blvd", "Elm St", "Cedar Ln"])
        return f"{num} {street}"

    if dt == "zip_code":
        return str(random.randint(10000, 99999))

    if dt == "city":
        return random.choice(["New York", "Los Angeles", "Chicago", "Houston", "Phoenix"])

    return f"random_{data_type}_{random.randint(1000, 9999)}"


def _user_profile() -> dict:
    """Read identity fields from long-term memory."""
    try:
        if _MEMORY_PATH.exists():
            data     = json.loads(_MEMORY_PATH.read_text(encoding="utf-8"))
            identity = data.get("identity", {})
            return {k: v.get("value", "") for k, v in identity.items()}
    except Exception:
        pass
    return {}


def _click(x=None, y=None, button: str = "left", clicks: int = 1) -> str:
    _require_pyautogui()
    if x is not None and y is not None:
        pyautogui.click(x, y, button=button, clicks=clicks)
        return f"{'Double-c' if clicks == 2 else 'C'}licked ({x}, {y}) [{button}]"
    pyautogui.click(button=button, clicks=clicks)
    return f"Clicked at current position [{button}]"


def _hotkey(*keys) -> str:
    _require_pyautogui()
    pyautogui.hotkey(*keys)
    return f"Hotkey: {'+'.join(keys)}"


def _press(key: str) -> str:
    _require_pyautogui()
    pyautogui.press(key)
    return f"Pressed: {key}"


def _scroll(direction: str = "down", amount: int = 3) -> str:
    _require_pyautogui()
    vertical   = direction in ("up", "down")
    clicks     = amount if direction in ("up", "right") else -amount
    pyautogui.scroll(clicks) if vertical else pyautogui.hscroll(clicks)
    return f"Scrolled {direction} x{amount}"


def _move(x: int, y: int, duration: float = 0.3) -> str:
    _require_pyautogui()
    pyautogui.moveTo(x, y, duration=duration)
    return f"Mouse -> ({x}, {y})"


def _drag(x1: int, y1: int, x2: int, y2: int, duration: float = 0.5) -> str:
    _require_pyautogui()
    pyautogui.moveTo(x1, y1, duration=0.2)
    pyautogui.dragTo(x2, y2, duration=duration, button="left")
    return f"Dragged ({x1},{y1}) -> ({x2},{y2})"


def _clipboard_get() -> str:
    if _PYPERCLIP:
        return pyperclip.paste()
    _hotkey("ctrl", "c")
    time.sleep(0.2)
    return "(copied - pyperclip unavailable for read)"


def _clipboard_paste(text: str, target: Optional[str] = None) -> Dict[str, Any]:
    if target:
        ok, msg, hwnd = _ensure_target_focus(target)
        if not ok:
            return {
                "success": False,
                "action": "paste",
                "target": target,
                "verified": False,
                "details": "",
                "error": msg
            }

    if not _PYPERCLIP:
        return {
            "success": False,
            "action": "paste",
            "target": target or _LAST_TARGET_APP or "active window",
            "verified": False,
            "details": "",
            "error": "pyperclip is not available"
        }

    _require_pyautogui()
    time.sleep(0.2)
    pyperclip.copy(text)
    time.sleep(0.1)
    pyautogui.hotkey("ctrl", "v")
    time.sleep(0.1)

    target_name = target or _LAST_TARGET_APP or "active window"
    return {
        "success": True,
        "action": "paste",
        "target": target_name,
        "verified": False,
        "details": f"Pasted {len(text)} characters into '{target_name}'.",
        "error": None
    }


def _screenshot(save_path: str | None = None) -> str:
    _require_pyautogui()
    path = _safe_screenshot_path(save_path)
    img  = pyautogui.screenshot()
    img.save(str(path))
    return f"Screenshot saved: {path}"


def _clear_field() -> str:
    _require_pyautogui()
    time.sleep(0.05)
    pyautogui.hotkey("ctrl", "a")
    time.sleep(0.1)
    pyautogui.press("delete")
    time.sleep(0.05)
    return "Field cleared"


def _focus_window_native(title: str) -> bool:
    if _get_os() != "windows":
        return False
    try:
        hwnd = _find_target_window(title)
        if hwnd:
            return _bring_to_foreground(hwnd)
    except Exception:
        pass
    return False


def _focus_window(title: str) -> str:
    os_name = _get_os()

    if os_name == "windows":
        hwnd = _find_target_window(title)
        if hwnd and _bring_to_foreground(hwnd):
            set_last_target(title, hwnd)
            return f"Focused window: {title} (HWND: {hwnd})"
        try:
            script = f'(New-Object -ComObject WScript.Shell).AppActivate("{title}")'
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                capture_output=True, timeout=5,
            )
            time.sleep(0.2)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (Windows) failed: {e}"

    if os_name == "mac":
        script = (
            f'tell application "System Events" to '
            f'set frontmost of (first process whose name contains "{title}") to true'
        )
        try:
            subprocess.run(
                ["osascript", "-e", script],
                capture_output=True, timeout=5,
            )
            time.sleep(0.3)
            return f"Focused window: {title}"
        except Exception as e:
            return f"focus_window (macOS) failed: {e}"

    if os_name == "linux":
        try:
            result = subprocess.run(
                ["wmctrl", "-a", title],
                capture_output=True, timeout=5,
            )
            if result.returncode == 0:
                time.sleep(0.3)
                return f"Focused window: {title}"
        except FileNotFoundError:
            pass
        try:
            result = subprocess.run(
                ["xdotool", "search", "--name", title, "windowactivate"],
                capture_output=True, timeout=5,
            )
            if result.returncode == 0:
                time.sleep(0.3)
                return f"Focused window: {title}"
        except FileNotFoundError:
            return "focus_window (Linux) requires wmctrl or xdotool"
        except Exception as e:
            return f"focus_window (Linux) failed: {e}"

    return f"focus_window: unknown OS '{os_name}'"


def _type(text: str, target: Optional[str] = None, interval: float = 0.03) -> Dict[str, Any]:
    ok, msg, hwnd = _ensure_target_focus(target)
    if not ok:
        return {
            "success": False,
            "action": "type",
            "target": target or "unknown",
            "verified": False,
            "details": "",
            "error": msg
        }

    _require_pyautogui()
    time.sleep(0.3)

    norm_text = (text or "").replace("\r\n", "\n")
    pyautogui.typewrite(norm_text, interval=interval)

    target_name = target or _LAST_TARGET_APP or "active window"
    return {
        "success": True,
        "action": "type",
        "target": target_name,
        "verified": False,
        "details": f"'{target_name}' was focused and {len(norm_text)} characters were dispatched, but exact text verification is unavailable.",
        "error": None
    }


def _smart_type(text: str, clear_first: bool = True, target: Optional[str] = None) -> Dict[str, Any]:
    ok, msg, hwnd = _ensure_target_focus(target)
    if not ok:
        return {
            "success": False,
            "action": "smart_type",
            "target": target or "unknown",
            "verified": False,
            "details": "",
            "error": msg
        }

    _require_pyautogui()
    time.sleep(0.3)

    if clear_first:
        _clear_field()
        time.sleep(0.1)

    norm_text = (text or "").replace("\r\n", "\n")

    # For very large text blocks (> 200 characters), clipboard paste is an optional separate path
    if len(norm_text) > 200 and _PYPERCLIP:
        pyperclip.copy(norm_text)
        time.sleep(0.1)
        pyautogui.hotkey("ctrl", "v")
        time.sleep(0.1)
        target_name = target or _LAST_TARGET_APP or "active window"
        return {
            "success": True,
            "action": "smart_type",
            "target": target_name,
            "verified": False,
            "details": f"'{target_name}' was focused and {len(norm_text)} characters were pasted via clipboard, but exact text verification is unavailable.",
            "error": None
        }

    pyautogui.typewrite(norm_text, interval=0.03)
    target_name = target or _LAST_TARGET_APP or "active window"
    return {
        "success": True,
        "action": "smart_type",
        "target": target_name,
        "verified": False,
        "details": f"'{target_name}' was focused and {len(norm_text)} characters were dispatched, but exact text verification is unavailable.",
        "error": None
    }


def _create_powerpoint_slide(heading: str) -> Dict[str, Any]:
    """Automates PowerPoint slide creation and verifies the heading."""
    heading = (heading or "").strip()
    if not heading:
        return {
            "success": False,
            "action": "powerpoint_slide",
            "target": "PowerPoint",
            "verified": False,
            "error": "No slide heading provided."
        }
    try:
        import win32com.client
        ppt = win32com.client.Dispatch("PowerPoint.Application")
        ppt.Visible = True
        if ppt.Presentations.Count > 0:
            pres = ppt.ActivePresentation
        else:
            pres = ppt.Presentations.Add()

        slide = pres.Slides.Add(pres.Slides.Count + 1, 1)  # 1 = ppLayoutTitle
        if slide.Shapes.HasTitle:
            slide.Shapes.Title.TextFrame.TextRange.Text = heading
            verified_heading = slide.Shapes.Title.TextFrame.TextRange.Text
            set_last_target("powerpoint")
            return {
                "success": True,
                "action": "powerpoint_slide",
                "target": "PowerPoint",
                "verified": True,
                "details": f"PowerPoint slide created with heading: '{verified_heading}'",
                "error": None
            }
        return {
            "success": False,
            "action": "powerpoint_slide",
            "target": "PowerPoint",
            "verified": False,
            "error": "Slide was added but title shape was not found."
        }
    except Exception as e:
        return {
            "success": False,
            "action": "powerpoint_slide",
            "target": "PowerPoint",
            "verified": False,
            "error": f"PowerPoint automation could not be completed: {e}"
        }


def _screen_find(description: str) -> tuple[int, int] | None:
    try:
        import base64
        from or_client import client

        _require_pyautogui()
        w, h  = pyautogui.size()
        img   = pyautogui.screenshot()
        buf   = io.BytesIO()
        img.save(buf, format="PNG")
        b64 = base64.b64encode(buf.getvalue()).decode()

        text = client.vision(
            f"This is a screenshot of a {w}x{h} pixel screen. "
            f"Locate the UI element: '{description}'. "
            f"Reply ONLY with center coordinates as: x,y - or NOT_FOUND",
            image_b64=b64,
            mime="image/png",
        )

        if "NOT_FOUND" in text.upper():
            return None
        match = re.search(r"(\d+)\s*,\s*(\d+)", text)
        if match:
            return int(match.group(1)), int(match.group(2))
    except Exception as e:
        print(f"[ComputerControl] screen_find failed: {e}")
    return None


def computer_control(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> Any:
    """
    Dispatch table for all computer control actions.
    """
    params = parameters or {}
    action = params.get("action", "").lower().strip()

    if not action:
        return "No action specified for computer_control."

    target_hint = params.get("target") or params.get("title") or params.get("app")

    if player:
        player.write_log(f"[Computer] {action}")

    try:
        print(f"[ComputerControl] > {action}  {params}")
    except Exception:
        pass

    try:
        if action in ("powerpoint_slide", "create_slide"):
            heading = params.get("heading") or params.get("text", "")
            return _create_powerpoint_slide(heading)

        if action == "type":
            return _type(params.get("text", ""), target=target_hint)

        if action == "smart_type":
            return _smart_type(
                params.get("text", ""),
                clear_first=params.get("clear_first", True),
                target=target_hint,
            )

        if action in ("click", "left_click"):
            return _click(params.get("x"), params.get("y"), "left", 1)

        if action == "double_click":
            return _click(params.get("x"), params.get("y"), "left", 2)

        if action == "right_click":
            return _click(params.get("x"), params.get("y"), "right", 1)

        if action == "move":
            return _move(int(params.get("x", 0)), int(params.get("y", 0)))

        if action == "drag":
            return _drag(
                int(params.get("x1", 0)), int(params.get("y1", 0)),
                int(params.get("x2", 0)), int(params.get("y2", 0)),
            )

        if action == "hotkey":
            raw  = params.get("keys", "")
            keys = [k.strip() for k in raw.split("+")] if isinstance(raw, str) else raw
            return _hotkey(*keys)

        if action == "press":
            return _press(params.get("key", "enter"))

        if action == "scroll":
            return _scroll(
                direction=params.get("direction", "down"),
                amount=int(params.get("amount", 3)),
            )

        if action == "copy":
            return _clipboard_get()

        if action == "paste":
            return _clipboard_paste(params.get("text", ""))

        if action == "screenshot":
            return _screenshot(params.get("path"))

        if action == "screen_find":
            coords = _screen_find(params.get("description", ""))
            return f"{coords[0]},{coords[1]}" if coords else "NOT_FOUND"

        if action == "screen_click":
            desc   = params.get("description", "")
            coords = _screen_find(desc)
            if coords:
                time.sleep(0.2)
                _click(x=coords[0], y=coords[1])
                return f"Clicked '{desc}' at {coords}"
            return f"Element not found on screen: '{desc}'"

        if action == "wait":
            secs = float(params.get("seconds", 1.0))
            secs = min(secs, 30.0)
            time.sleep(secs)
            return f"Waited {secs}s"

        if action == "clear_field":
            return _clear_field()

        if action == "focus_window":
            return _focus_window(params.get("title", ""))

        if action == "random_data":
            dt     = params.get("type", "name")
            result = _random_data(dt)
            try:
                print(f"[ComputerControl] random {dt} -> {result}")
            except Exception:
                pass
            return result

        if action == "user_data":
            field   = params.get("field", "name")
            profile = _user_profile()
            value   = profile.get(field, "")
            if not value:
                value = _random_data(field)
                try:
                    print(f"[ComputerControl] No '{field}' in memory, using random: {value}")
                except Exception:
                    pass
            return value

        return f"Unknown action: '{action}'"

    except Exception as e:
        try:
            print(f"[ComputerControl] ERROR {action}: {e}")
        except Exception:
            pass
        return f"computer_control '{action}' failed: {e}"

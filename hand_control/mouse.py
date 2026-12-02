"""
hand_control/mouse.py — Windows Mouse Controller with Smoothing & Deadzone

Translates normalized index fingertip coordinates into Windows screen coordinates.
Applies adaptive Exponential Moving Average (EMA) smoothing, interaction box mapping,
deadzone filtering, and native low-latency Windows user32 cursor manipulation.
"""

from __future__ import annotations

import math
import platform
import sys
import time
from typing import Optional, Tuple

_IS_WIN = platform.system().lower() == "windows"

if _IS_WIN:
    import ctypes
    from ctypes import wintypes
    _user32 = ctypes.windll.user32
    MOUSEEVENTF_LEFTDOWN = 0x0002
    MOUSEEVENTF_LEFTUP   = 0x0004
    MOUSEEVENTF_WHEEL    = 0x0800
else:
    _user32 = None

try:
    import pyautogui
    pyautogui.FAILSAFE = False
    pyautogui.PAUSE    = 0.0
    _PYAUTOGUI = True
except ImportError:
    _PYAUTOGUI = False


class MouseController:
    """
    High-performance Windows cursor controller.
    Features:
    - Zero-latency native ctypes cursor movement
    - Adaptive smoothing (responsive when moving, stable when hovering)
    - Dead-zone filtering to eliminate micro-jitter
    - Interaction frame mapping with comfort margins
    - Single-click execution with hardware event emulation
    """

    def __init__(
        self,
        enabled: bool = False,
        margin_x: float = 0.14,
        margin_y: float = 0.16,
        dead_zone_px: float = 3.0,
        sensitivity: float = 1.0,
    ):
        self._enabled = enabled
        self._margin_x = margin_x
        self._margin_y = margin_y
        self._dead_zone = dead_zone_px
        self._sensitivity = sensitivity

        self._screen_w, self._screen_h = self._get_screen_dimensions()

        self._prev_x: Optional[float] = None
        self._prev_y: Optional[float] = None
        self._curr_screen_pos: Optional[Tuple[int, int]] = None

    @property
    def enabled(self) -> bool:
        return self._enabled

    @enabled.setter
    def enabled(self, val: bool) -> None:
        self._enabled = val
        if not val:
            self.reset()

    @property
    def screen_dimensions(self) -> Tuple[int, int]:
        return (self._screen_w, self._screen_h)

    @property
    def current_screen_pos(self) -> Optional[Tuple[int, int]]:
        return self._curr_screen_pos

    def _get_screen_dimensions(self) -> Tuple[int, int]:
        if _IS_WIN and _user32:
            try:
                w = _user32.GetSystemMetrics(0)
                h = _user32.GetSystemMetrics(1)
                if w > 0 and h > 0:
                    return w, h
            except Exception:
                pass

        if _PYAUTOGUI:
            try:
                sz = pyautogui.size()
                return sz.width, sz.height
            except Exception:
                pass

        return 1920, 1080

    def reset(self) -> None:
        """Clears smoothing history to prevent cursor jumps on re-acquisition."""
        self._prev_x = None
        self._prev_y = None
        self._curr_screen_pos = None

    def map_normalized_coords(self, norm_x: float, norm_y: float) -> Tuple[int, int]:
        """
        Maps normalized camera coordinates [0.0, 1.0] to screen pixel coordinates
        using an inner interaction region for ergonomic comfort.
        """
        # Remap [margin_x, 1 - margin_x] -> [0.0, 1.0]
        mx = self._margin_x
        my = self._margin_y

        rel_x = (norm_x - mx) / max(1e-5, (1.0 - 2 * mx))
        rel_y = (norm_y - my) / max(1e-5, (1.0 - 2 * my))

        # Apply sensitivity centered around 0.5
        if self._sensitivity != 1.0:
            rel_x = 0.5 + (rel_x - 0.5) * self._sensitivity
            rel_y = 0.5 + (rel_y - 0.5) * self._sensitivity

        # Clamp to screen bounds
        clamped_x = max(0.0, min(1.0, rel_x))
        clamped_y = max(0.0, min(1.0, rel_y))

        target_px_x = int(clamped_x * (self._screen_w - 1))
        target_px_y = int(clamped_y * (self._screen_h - 1))

        return target_px_x, target_px_y

    def update_cursor(self, norm_x: float, norm_y: float) -> Optional[Tuple[int, int]]:
        """
        Calculates smoothed screen position and, if enabled, physically moves the Windows cursor.
        Returns the mapped (screen_x, screen_y) tuple for UI feedback.
        """
        target_x, target_y = self.map_normalized_coords(norm_x, norm_y)

        if self._prev_x is None or self._prev_y is None:
            self._prev_x = float(target_x)
            self._prev_y = float(target_y)
            self._curr_screen_pos = (target_x, target_y)
            if self._enabled:
                self._move_windows_cursor(target_x, target_y)
            return self._curr_screen_pos

        # Compute delta from previous position
        dx = target_x - self._prev_x
        dy = target_y - self._prev_y
        dist = math.hypot(dx, dy)

        # Dead-zone check: if movement is tiny, lock position to prevent hover tremor
        if dist < self._dead_zone:
            return self._curr_screen_pos

        # Adaptive smoothing factor (alpha):
        # Fast finger motion -> higher alpha (minimal lag)
        # Slow finger motion -> lower alpha (smoother precision)
        velocity_factor = min(1.0, dist / 120.0)
        alpha = 0.28 + 0.45 * velocity_factor

        smooth_x = self._prev_x + alpha * dx
        smooth_y = self._prev_y + alpha * dy

        self._prev_x = smooth_x
        self._prev_y = smooth_y

        final_x = int(round(smooth_x))
        final_y = int(round(smooth_y))
        self._curr_screen_pos = (final_x, final_y)

        if self._enabled:
            self._move_windows_cursor(final_x, final_y)

        return self._curr_screen_pos

    def _move_windows_cursor(self, x: int, y: int) -> None:
        """Sends native cursor move signal to Windows."""
        if _IS_WIN and _user32:
            try:
                _user32.SetCursorPos(x, y)
                return
            except Exception:
                pass

        if _PYAUTOGUI:
            try:
                pyautogui.moveTo(x, y, _pause=False)
            except Exception:
                pass

    def left_click(self) -> None:
        """Executes an instantaneous native Windows left click."""
        if not self._enabled:
            return

        if _IS_WIN and _user32:
            try:
                _user32.mouse_event(MOUSEEVENTF_LEFTDOWN, 0, 0, 0, 0)
                time.sleep(0.015)
                _user32.mouse_event(MOUSEEVENTF_LEFTUP, 0, 0, 0, 0)
                return
            except Exception:
                pass

        if _PYAUTOGUI:
            try:
                pyautogui.click()
            except Exception:
                pass

    def scroll(self, clicks: int) -> None:
        """
        Executes native Windows vertical mouse wheel scrolling.
        Positive clicks = scroll UP (away from user, page up).
        Negative clicks = scroll DOWN (toward user, page down).
        Each standard Windows wheel click is WHEEL_DELTA (120 units).
        """
        if not self._enabled or clicks == 0:
            return

        if _IS_WIN and _user32:
            try:
                delta = int(clicks * 120)
                _user32.mouse_event(MOUSEEVENTF_WHEEL, 0, 0, delta & 0xFFFFFFFF, 0)
                return
            except Exception:
                pass

        if _PYAUTOGUI:
            try:
                pyautogui.scroll(clicks)
            except Exception:
                pass

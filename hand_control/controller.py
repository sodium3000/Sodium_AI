"""
hand_control/controller.py — Central Coordinator for JARVIS Hand Control Mode

Coordinates CameraManager, HandTracker, GestureInterpreter, and MouseController.
Implements the startup countdown phase, lost-hand safety pauses, thread-safe frame
delivery for Qt presentation, and complete camera resource release upon stopping.
"""

from __future__ import annotations

import math
import threading
import time
from typing import Callable, Dict, Optional, Tuple

import cv2
import numpy as np

from hand_control.camera import CameraManager
from hand_control.gestures import GestureInterpreter, GestureType, IndexFingerState, PinchState, ScrollState, ThumbState
from hand_control.mouse import MouseController
from hand_control.tracker import HandTracker, HandTrackingResult, render_hand_hud


class HandControlController:
    """
    Central controller orchestrating real-time vision, gesture detection,
    and Windows cursor interaction.
    """

    def __init__(
        self,
        camera_index: Optional[int] = None,
        on_frame_ready: Optional[Callable[[np.ndarray], None]] = None,
        on_status_update: Optional[Callable[[Dict], None]] = None,
        on_log_message: Optional[Callable[[str], None]] = None,
    ):
        self.on_frame_ready = on_frame_ready
        self.on_status_update = on_status_update
        self.on_log_message = on_log_message

        self._camera = CameraManager(camera_index=camera_index)
        self._tracker = HandTracker()
        self._gestures = GestureInterpreter()
        self._mouse = MouseController(enabled=False)

        self._running = False
        self._thread: Optional[threading.Thread] = None
        self._state = "STOPPED"  # "INITIALIZING" | "COUNTDOWN" | "ACTIVE" | "STOPPED"

        self._countdown_start_t: float = 0.0
        self._countdown_duration: float = 3.0
        self._countdown_val: int = 3

        self._hand_seen_once = False
        self._lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def state(self) -> str:
        return self._state

    def _log(self, msg: str) -> None:
        if self.on_log_message:
            try:
                self.on_log_message(msg)
            except Exception:
                pass
        print(f"[HandControl] {msg}")

    def start(self) -> bool:
        """
        Starts Hand Control mode.
        Begins in INITIALIZING phase with mouse control strictly disabled.
        """
        with self._lock:
            if self._running:
                return True

            self._state = "INITIALIZING"
            self._hand_seen_once = False
            self._countdown_val = 3
            self._mouse.enabled = False
            self._gestures.reset()

            self._log("SYS: Initializing camera for Hand Control...")
            ok = self._camera.start()
            if not ok:
                self._state = "STOPPED"
                self._log("ERR: Failed to open camera for Hand Control.")
                return False

            self._running = True
            self._thread = threading.Thread(target=self._loop, daemon=True, name="HandControlControllerLoop")
            self._thread.start()
            self._log(f"SYS: Hand Control camera active ({self._camera.resolution[0]}x{self._camera.resolution[1]}). Waiting for hand...")
            return True

    def stop(self) -> None:
        """
        Immediately stops Hand Control mode:
        - Stops mouse movements and gestures
        - Halts CV processing loop
        - Releases webcam hardware device completely
        """
        with self._lock:
            if not self._running and self._state == "STOPPED":
                return

            self._running = False
            self._state = "STOPPED"
            self._mouse.enabled = False
            self._mouse.reset()
            self._gestures.reset()

        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
            self._thread = None

        # Cleanly release camera device
        self._camera.stop()
        try:
            from core.cursor_lock import get_cursor_lock, CursorOwner
            get_cursor_lock().release(CursorOwner.HAND_CONTROL)
        except Exception:
            pass
        self._log("SYS: Hand Control stopped. Camera released.")

    def _loop(self) -> None:
        """Main real-time CV pipeline loop."""
        while self._running:
            has_frame, raw_frame, fps, res = self._camera.read()
            if not has_frame or raw_frame is None:
                time.sleep(0.01)
                continue

            # Mirror frame horizontally so user moves right -> hand in video moves right
            mirrored_frame = cv2.flip(raw_frame, 1)

            # 1. Detect hands and landmarks
            tracking: HandTrackingResult = self._tracker.process_frame(mirrored_frame)

            # 2. State Progression: INITIALIZING -> COUNTDOWN -> ACTIVE
            now = time.time()
            if self._state == "INITIALIZING":
                self._mouse.enabled = False
                if tracking.detected and tracking.index_tip is not None:
                    self._hand_seen_once = True
                    self._state = "COUNTDOWN"
                    self._countdown_start_t = now
                    self._log("SYS: Hand detected. Control activates in 3 seconds...")

            elif self._state == "COUNTDOWN":
                self._mouse.enabled = False
                if not tracking.detected:
                    # Hand lost during countdown -> pause back to INITIALIZING
                    self._state = "INITIALIZING"
                    self._countdown_val = 3
                else:
                    elapsed = now - self._countdown_start_t
                    remaining = max(0.0, self._countdown_duration - elapsed)
                    self._countdown_val = int(math.ceil(remaining))
                    if remaining <= 0.05:
                        self._state = "ACTIVE"
                        self._mouse.enabled = True
                        self._log("SYS: Hand Control ACTIVE! Controlling cursor.")

            # 3. Gesture Interpretation
            gesture_res = self._gestures.update(tracking)

            # 4. Mouse Action Execution (Only when ACTIVE)
            screen_pos: Optional[Tuple[int, int]] = None
            cursor_active = False

            if self._state == "ACTIVE":
                try:
                    from core.cursor_lock import get_cursor_lock, CursorOwner
                    can_own = get_cursor_lock().can_control(CursorOwner.HAND_CONTROL)
                    if can_own:
                        get_cursor_lock().acquire(CursorOwner.HAND_CONTROL)
                except Exception:
                    can_own = True

                if not can_own:
                    # Cursor is owned by another system (e.g. JARVIS PHYSICAL_BROWSER_CONTROL)
                    cursor_active = False
                    if tracking.detected and gesture_res.index_pos_norm is not None:
                        screen_pos = self._mouse.map_normalized_coords(
                            gesture_res.index_pos_norm[0],
                            gesture_res.index_pos_norm[1],
                        )
                elif tracking.detected and gesture_res.index_pos_norm is not None:
                    cursor_active = True
                    # Update mouse position if not suppressed during scroll swat
                    if not gesture_res.suppress_cursor:
                        screen_pos = self._mouse.update_cursor(
                            gesture_res.index_pos_norm[0],
                            gesture_res.index_pos_norm[1],
                        )
                    else:
                        screen_pos = self._mouse.current_screen_pos

                    # Trigger scroll if gesture state machine fired
                    if gesture_res.should_scroll:
                        direction = "UP" if gesture_res.scroll_clicks > 0 else "DOWN"
                        self._log(f"ACTION: SCROLL {direction} ({abs(gesture_res.scroll_clicks)} clicks) triggered via Hand Swat.")
                        self._mouse.scroll(gesture_res.scroll_clicks)

                    # Trigger single click if gesture state machine fired
                    if gesture_res.should_left_click:
                        self._log("ACTION: LEFT CLICK triggered via Thumb Bend.")
                        self._mouse.left_click()
                else:
                    # Lost-hand safety: hand not detected -> pause mouse
                    cursor_active = False
                    self._mouse.reset()
                    try:
                        from core.cursor_lock import get_cursor_lock, CursorOwner
                        get_cursor_lock().release(CursorOwner.HAND_CONTROL)
                    except Exception:
                        pass
            else:
                # In INITIALIZING or COUNTDOWN: map coordinates for visual feedback only
                if tracking.detected and gesture_res.index_pos_norm is not None:
                    screen_pos = self._mouse.map_normalized_coords(
                        gesture_res.index_pos_norm[0],
                        gesture_res.index_pos_norm[1],
                    )

            # 5. Render HUD Overlay over Camera Feed
            hud_frame = render_hand_hud(
                frame=mirrored_frame,
                tracking=tracking,
                gesture_name=gesture_res.gesture.value,
                cursor_active=cursor_active,
                screen_pos=screen_pos,
                fps=fps,
                res=res,
                scroll_state=gesture_res.scroll_state.value,
                is_open_hand=gesture_res.is_open_hand,
            )

            # Draw Countdown overlay on the frame if in countdown phase
            if self._state == "COUNTDOWN":
                self._render_countdown_overlay(hud_frame, self._countdown_val)
            elif self._state == "INITIALIZING":
                self._render_init_overlay(hud_frame)

            # 6. Dispatch Frame to UI
            if self.on_frame_ready:
                try:
                    self.on_frame_ready(hud_frame)
                except Exception:
                    pass

            # 7. Dispatch Status Telemetry to UI
            if self.on_status_update:
                telemetry = {
                    "state": self._state,
                    "camera_status": "ACTIVE" if self._camera.is_running else "OFFLINE",
                    "hand_status": "DETECTED" if tracking.detected else "NOT DETECTED",
                    "hands_count": tracking.hands_count,
                    "index_status": "DETECTED" if tracking.index_tip else "NOT DETECTED",
                    "thumb_status": "DETECTED" if tracking.thumb_tip else "NOT DETECTED",
                    "gesture": gesture_res.gesture.value,
                    "cursor_status": "ACTIVE" if cursor_active else "PAUSED",
                    "thumb_state": gesture_res.thumb_state.value,
                    "index_state": gesture_res.thumb_state.value,
                    "pinch_status": gesture_res.thumb_state.value,
                    "scroll_state": gesture_res.scroll_state.value,
                    "is_open_hand": gesture_res.is_open_hand,
                    "scroll_clicks": gesture_res.scroll_clicks,
                    "should_scroll": gesture_res.should_scroll,
                    "vertical_velocity": gesture_res.vertical_velocity,
                    "swipe_displacement": gesture_res.swipe_displacement,
                    "click_status": "CLICKING" if gesture_res.should_left_click else ("HOLDING" if gesture_res.thumb_state == ThumbState.BENT_HOLD else "READY"),
                    "action_text": gesture_res.action_text,
                    "flexion_ratio": gesture_res.flexion_ratio,
                    "thumb_ratio": gesture_res.thumb_ratio,
                    "ip_angle": gesture_res.ip_angle,
                    "pip_angle": gesture_res.ip_angle,
                    "pinch_dist": gesture_res.flexion_ratio,
                    "fps": fps,
                    "res_text": f"{res[0]}x{res[1]}",
                    "screen_pos": screen_pos,
                    "countdown": self._countdown_val,
                }
                try:
                    self.on_status_update(telemetry)
                except Exception:
                    pass

            time.sleep(0.01)

    def _render_init_overlay(self, frame: np.ndarray) -> None:
        h, w = frame.shape[:2]
        cx, cy = w // 2, h // 2
        box_w, box_h = 320, 60
        x1, y1 = cx - box_w // 2, cy - box_h // 2
        overlay = frame.copy()
        cv2.rectangle(overlay, (x1, y1), (x1 + box_w, y1 + box_h), (0, 10, 20), -1)
        cv2.rectangle(overlay, (x1, y1), (x1 + box_w, y1 + box_h), (255, 212, 0), 1)
        cv2.addWeighted(overlay, 0.75, frame, 0.25, 0, frame)

        cv2.putText(frame, "HAND CONTROL INITIALIZING", (x1 + 18, y1 + 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.52, (255, 212, 0), 1, cv2.LINE_AA)
        cv2.putText(frame, "Show hand to camera to begin", (x1 + 35, y1 + 46),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.42, (150, 255, 255), 1, cv2.LINE_AA)

    def _render_countdown_overlay(self, frame: np.ndarray, count: int) -> None:
        h, w = frame.shape[:2]
        cx, cy = w // 2, h // 2
        box_w, box_h = 320, 90
        x1, y1 = cx - box_w // 2, cy - box_h // 2
        overlay = frame.copy()
        cv2.rectangle(overlay, (x1, y1), (x1 + box_w, y1 + box_h), (0, 10, 20), -1)
        cv2.rectangle(overlay, (x1, y1), (x1 + box_w, y1 + box_h), (0, 255, 120), 1)
        cv2.addWeighted(overlay, 0.75, frame, 0.25, 0, frame)

        cv2.putText(frame, "HAND DETECTED! ACTIVATING IN:", (x1 + 22, y1 + 28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.48, (0, 255, 120), 1, cv2.LINE_AA)
        cv2.putText(frame, str(count), (cx - 12, y1 + 72),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.3, (255, 255, 255), 2, cv2.LINE_AA)

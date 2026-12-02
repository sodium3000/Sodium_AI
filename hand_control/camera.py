"""
hand_control/camera.py — Webcam Capture Module for JARVIS Hand Control

Handles camera acquisition, resolution configuration, background threaded
frame capture for minimal latency, rolling FPS calculation, and proper
resource cleanup to prevent camera device locking.
"""

from __future__ import annotations

import json
import platform
import sys
import threading
import time
from pathlib import Path
from typing import Optional, Tuple
import cv2
import numpy as np


def _get_project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def get_configured_camera_index() -> int:
    """Reads saved camera_index from config/api_keys.json or autodetects."""
    config_path = _get_project_root() / "config" / "api_keys.json"
    if config_path.exists():
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
            if "camera_index" in cfg:
                return int(cfg["camera_index"])
        except Exception:
            pass

    # Autodetect working camera index 0..5
    is_win = platform.system().lower() == "windows"
    backend = cv2.CAP_DSHOW if is_win else cv2.CAP_ANY

    for idx in range(6):
        cap = cv2.VideoCapture(idx, backend)
        if not cap.isOpened():
            cap.release()
            continue
        # Read a test frame
        ret, frame = cap.read()
        cap.release()
        if ret and frame is not None and frame.mean() > 5:
            return idx

    return 0


class CameraManager:
    """
    Manages continuous video capture in a dedicated thread.
    Ensures zero-latency latest frames and clean camera release.
    """

    def __init__(self, camera_index: Optional[int] = None, width: int = 640, height: int = 480):
        self._preferred_index = camera_index
        self._target_w = width
        self._target_h = height

        self._cap: Optional[cv2.VideoCapture] = None
        self._thread: Optional[threading.Thread] = None
        self._running = False
        self._lock = threading.Lock()

        self._current_frame: Optional[np.ndarray] = None
        self._actual_w: int = width
        self._actual_h: int = height
        self._fps: float = 0.0
        self._frame_count: int = 0
        self._fps_last_t: float = time.time()
        self._last_frame_t: float = time.time()
        self._active_index: int = 0

    @property
    def is_running(self) -> bool:
        return self._running and self._cap is not None and self._cap.isOpened()

    @property
    def resolution(self) -> Tuple[int, int]:
        return (self._actual_w, self._actual_h)

    @property
    def fps(self) -> float:
        return round(self._fps, 1)

    @property
    def active_index(self) -> int:
        return self._active_index

    def start(self) -> bool:
        """
        Opens the webcam and starts the background capture thread.
        Returns True if camera successfully initialized.
        """
        with self._lock:
            if self._running:
                return True

            idx = self._preferred_index if self._preferred_index is not None else get_configured_camera_index()
            self._active_index = idx

            is_win = platform.system().lower() == "windows"
            backend = cv2.CAP_DSHOW if is_win else cv2.CAP_ANY

            cap = cv2.VideoCapture(idx, backend)
            if not cap.isOpened():
                # Fallback to default backend if DSHOW failed
                cap = cv2.VideoCapture(idx)

            if not cap.isOpened():
                print(f"[HandControl:Camera] [ERROR] Failed to open camera at index {idx}")
                return False

            cap.set(cv2.CAP_PROP_FRAME_WIDTH, self._target_w)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self._target_h)

            # Warmup
            for _ in range(3):
                cap.read()

            ret, test_frame = cap.read()
            if not ret or test_frame is None:
                cap.release()
                print(f"[HandControl:Camera] [ERROR] Camera opened at index {idx} but returned no frame")
                return False

            h, w = test_frame.shape[:2]
            self._actual_w = w
            self._actual_h = h
            self._current_frame = test_frame
            self._cap = cap
            self._running = True
            self._fps_last_t = time.time()
            self._frame_count = 0

            self._thread = threading.Thread(target=self._capture_worker, daemon=True, name="HandControlCamThread")
            self._thread.start()
            print(f"[HandControl:Camera] [OK] Camera active: index {idx}, {w}x{h}")
            return True

    def _capture_worker(self) -> None:
        """Background thread loop keeping the frame buffer flushed with the latest frame."""
        fps_timer = time.time()
        frames_in_sec = 0

        while self._running and self._cap is not None:
            ret, frame = self._cap.read()
            if not ret or frame is None:
                time.sleep(0.01)
                continue

            now = time.time()
            frames_in_sec += 1
            elapsed = now - fps_timer
            if elapsed >= 0.5:
                self._fps = frames_in_sec / elapsed
                frames_in_sec = 0
                fps_timer = now

            with self._lock:
                self._current_frame = frame
                self._last_frame_t = now

            # Small yield so we don't hog CPU in tight spin
            time.sleep(0.005)

    def read(self) -> Tuple[bool, Optional[np.ndarray], float, Tuple[int, int]]:
        """
        Retrieves the latest available camera frame without blocking.
        Returns (has_frame, frame_bgr, fps, (width, height)).
        """
        with self._lock:
            if not self._running or self._current_frame is None:
                return False, None, 0.0, (self._actual_w, self._actual_h)
            # Return a copy to avoid threading race conditions during drawing
            return True, self._current_frame.copy(), self._fps, (self._actual_w, self._actual_h)

    def stop(self) -> None:
        """
        Stops the capture worker and cleanly releases the webcam device.
        Guarantees that the camera is freed for other applications or future sessions.
        """
        self._running = False

        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=1.5)
            self._thread = None

        with self._lock:
            if self._cap is not None:
                try:
                    self._cap.release()
                except Exception as e:
                    print(f"[HandControl:Camera] ⚠️ Error during cap.release(): {e}")
                finally:
                    self._cap = None

            self._current_frame = None
            print("[HandControl:Camera] [STOP] Camera released.")

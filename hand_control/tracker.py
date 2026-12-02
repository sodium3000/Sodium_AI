"""
hand_control/tracker.py — MediaPipe Hand Tracking and HUD Overlay Renderer

Performs local hand detection, extracts 21 3D hand landmarks, computes
hand bounding boxes, and renders the visible hand skeleton, highlighted fingertips,
and diagnostic HUD graphics directly onto the camera frames.
"""

from __future__ import annotations

import os
import sys
import math
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Tuple

import cv2
import numpy as np

try:
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision
    _MP_OK = True
except ImportError:
    _MP_OK = False


def _get_project_root() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


# 21 Hand Connections for skeletal drawing
HAND_CONNECTIONS: List[Tuple[int, int]] = [
    # Thumb
    (0, 1), (1, 2), (2, 3), (3, 4),
    # Index finger
    (0, 5), (5, 6), (6, 7), (7, 8),
    # Middle finger
    (5, 9), (9, 10), (10, 11), (11, 12),
    # Ring finger
    (9, 13), (13, 14), (14, 15), (15, 16),
    # Pinky
    (13, 17), (0, 17), (17, 18), (18, 19), (19, 20),
]


@dataclass
class HandLandmark:
    x: float  # [0.0, 1.0]
    y: float  # [0.0, 1.0]
    z: float
    px: int   # pixel x
    py: int   # pixel y


@dataclass
class HandTrackingResult:
    detected: bool = False
    hands_count: int = 0
    landmarks: List[HandLandmark] = field(default_factory=list)
    index_tip: Optional[HandLandmark] = None
    index_dip: Optional[HandLandmark] = None
    index_pip: Optional[HandLandmark] = None
    index_mcp: Optional[HandLandmark] = None
    thumb_tip: Optional[HandLandmark] = None
    thumb_ip: Optional[HandLandmark] = None
    thumb_mcp: Optional[HandLandmark] = None
    thumb_cmc: Optional[HandLandmark] = None
    wrist: Optional[HandLandmark] = None
    bbox: Optional[Tuple[int, int, int, int]] = None  # (min_x, min_y, max_x, max_y)
    hand_size: float = 0.0  # reference pixel distance (wrist to middle MCP)


class HandTracker:
    """
    Local hand detection and tracking engine using Google MediaPipe HandLandmarker.
    Operates entirely offline on the local CPU without network dependencies.
    """

    MODEL_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"

    def __init__(self, model_path: Optional[str] = None):
        self._detector: Optional[mp_vision.HandLandmarker] = None
        self._model_path = self._resolve_model_path(model_path)
        self._init_detector()

    def _resolve_model_path(self, custom_path: Optional[str]) -> Path:
        if custom_path:
            p = Path(custom_path)
            if p.exists():
                return p

        models_dir = _get_project_root() / "hand_control" / "models"
        models_dir.mkdir(parents=True, exist_ok=True)
        target = models_dir / "hand_landmarker.task"

        if not target.exists() or target.stat().st_size < 1000:
            print(f"[HandControl:Tracker] Downloading local model to {target}...")
            urllib.request.urlretrieve(self.MODEL_URL, str(target))
            print(f"[HandControl:Tracker] [OK] Model downloaded ({target.stat().st_size} bytes)")

        return target

    def _init_detector(self) -> None:
        if not _MP_OK:
            print("[HandControl:Tracker] [ERROR] MediaPipe is not installed.")
            return

        try:
            base_options = mp_python.BaseOptions(model_asset_path=str(self._model_path))
            options = mp_vision.HandLandmarkerOptions(
                base_options=base_options,
                num_hands=2,
                min_hand_detection_confidence=0.55,
                min_hand_presence_confidence=0.55,
                min_tracking_confidence=0.55,
                running_mode=mp_vision.RunningMode.IMAGE,
            )
            self._detector = mp_vision.HandLandmarker.create_from_options(options)
            print("[HandControl:Tracker] [OK] MediaPipe HandLandmarker ready.")
        except Exception as e:
            print(f"[HandControl:Tracker] [ERROR] Error initializing HandLandmarker: {e}")
            self._detector = None

    def process_frame(self, frame_bgr: np.ndarray) -> HandTrackingResult:
        """
        Processes a BGR image frame and extracts hand landmark data.
        Returns a structured HandTrackingResult.
        """
        result = HandTrackingResult()

        if self._detector is None or frame_bgr is None:
            return result

        h, w = frame_bgr.shape[:2]
        frame_rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)

        try:
            detection = self._detector.detect(mp_image)
        except Exception as e:
            print(f"[HandControl:Tracker] Detection error: {e}")
            return result

        if not detection.hand_landmarks:
            return result

        result.detected = True
        result.hands_count = len(detection.hand_landmarks)

        # Use the primary detected hand (index 0)
        primary_landmarks = detection.hand_landmarks[0]
        parsed_landmarks: List[HandLandmark] = []

        xs: List[int] = []
        ys: List[int] = []

        for lm in primary_landmarks:
            px = int(np.clip(lm.x * w, 0, w - 1))
            py = int(np.clip(lm.y * h, 0, h - 1))
            xs.append(px)
            ys.append(py)
            parsed_landmarks.append(HandLandmark(
                x=float(lm.x),
                y=float(lm.y),
                z=float(lm.z),
                px=px,
                py=py,
            ))

        result.landmarks = parsed_landmarks

        if len(parsed_landmarks) >= 21:
            result.wrist = parsed_landmarks[0]
            result.thumb_cmc = parsed_landmarks[1]
            result.thumb_mcp = parsed_landmarks[2]
            result.thumb_ip = parsed_landmarks[3]
            result.thumb_tip = parsed_landmarks[4]
            result.index_mcp = parsed_landmarks[5]
            result.index_pip = parsed_landmarks[6]
            result.index_dip = parsed_landmarks[7]
            result.index_tip = parsed_landmarks[8]

            # Bounding box with 15px margin
            pad = 16
            min_x = max(0, min(xs) - pad)
            min_y = max(0, min(ys) - pad)
            max_x = min(w - 1, max(xs) + pad)
            max_y = min(h - 1, max(ys) + pad)
            result.bbox = (min_x, min_y, max_x, max_y)

            # Hand reference scale (distance between wrist landmark 0 and middle MCP landmark 9)
            wrist_px = (parsed_landmarks[0].px, parsed_landmarks[0].py)
            middle_mcp_px = (parsed_landmarks[9].px, parsed_landmarks[9].py)
            dist = math.hypot(wrist_px[0] - middle_mcp_px[0], wrist_px[1] - middle_mcp_px[1])
            result.hand_size = max(dist, 10.0)

        return result

    def close(self) -> None:
        """Closes the MediaPipe detector and frees native memory."""
        if self._detector is not None:
            try:
                self._detector.close()
            except Exception:
                pass
            self._detector = None


def render_hand_hud(
    frame: np.ndarray,
    tracking: HandTrackingResult,
    gesture_name: str = "MOVE",
    cursor_active: bool = False,
    screen_pos: Optional[Tuple[int, int]] = None,
    fps: float = 0.0,
    res: Tuple[int, int] = (640, 480),
    scroll_state: str = "READY",
    is_open_hand: bool = False,
) -> np.ndarray:
    """
    Renders the visible hand skeleton, highlighted fingertips, HUD bounding box,
    visual cursor target, palm center indicator, and telemetry diagnostics directly onto the video frame.
    """
    canvas = frame.copy()
    h, w = canvas.shape[:2]

    # HUD Color Palette (BGR)
    CYAN_BRIGHT = (255, 212, 0)
    CYAN_DIM    = (160, 110, 0)
    AMBER       = (0, 165, 255)
    GREEN       = (100, 255, 0)
    WHITE       = (255, 255, 255)
    RED         = (60, 60, 255)
    DARK_BG     = (14, 13, 0)

    if tracking.detected and len(tracking.landmarks) >= 21:
        lms = tracking.landmarks

        # 1. Draw Skeleton Connections
        for start_idx, end_idx in HAND_CONNECTIONS:
            pt1 = (lms[start_idx].px, lms[start_idx].py)
            pt2 = (lms[end_idx].px, lms[end_idx].py)
            # Glowing skeleton lines
            cv2.line(canvas, pt1, pt2, CYAN_DIM, 3, cv2.LINE_AA)
            cv2.line(canvas, pt1, pt2, CYAN_BRIGHT, 1, cv2.LINE_AA)

        # 2. Draw Landmark Joints
        for i, lm in enumerate(lms):
            # Skip fingertips (they get custom highlights below)
            if i in (4, 8):
                continue
            pt = (lm.px, lm.py)
            cv2.circle(canvas, pt, 4, CYAN_BRIGHT, -1, cv2.LINE_AA)
            cv2.circle(canvas, pt, 2, DARK_BG, -1, cv2.LINE_AA)

        # 3. Highlight Thumb Fingertip (Landmark 4)
        if tracking.thumb_tip:
            t_pt = (tracking.thumb_tip.px, tracking.thumb_tip.py)
            is_thumb_active = ("BENT" in gesture_name or "CLICK" in gesture_name)
            t_col = GREEN if is_thumb_active else AMBER
            cv2.circle(canvas, t_pt, 9, t_col, 2, cv2.LINE_AA)
            cv2.circle(canvas, t_pt, 4, t_col, -1, cv2.LINE_AA)
            t_lbl = "THUMB [CLICK]" if is_thumb_active else "THUMB"
            cv2.putText(canvas, t_lbl, (t_pt[0] - 28, t_pt[1] - 12),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.35, t_col, 1, cv2.LINE_AA)

        # 4. Highlight Index Fingertip & Visual Cursor Indicator (Landmark 8)
        if tracking.index_tip:
            idx_pt = (tracking.index_tip.px, tracking.index_tip.py)
            # Outer targeting reticle ring
            ring_col = GREEN if cursor_active else CYAN_BRIGHT
            cv2.circle(canvas, idx_pt, 12, ring_col, 2, cv2.LINE_AA)
            # Crosshair tick marks
            cv2.line(canvas, (idx_pt[0] - 16, idx_pt[1]), (idx_pt[0] - 6, idx_pt[1]), ring_col, 1, cv2.LINE_AA)
            cv2.line(canvas, (idx_pt[0] + 6, idx_pt[1]), (idx_pt[0] + 16, idx_pt[1]), ring_col, 1, cv2.LINE_AA)
            cv2.line(canvas, (idx_pt[0], idx_pt[1] - 16), (idx_pt[0], idx_pt[1] - 6), ring_col, 1, cv2.LINE_AA)
            cv2.line(canvas, (idx_pt[0], idx_pt[1] + 6), (idx_pt[0], idx_pt[1] + 16), ring_col, 1, cv2.LINE_AA)
            # Center focal dot
            cv2.circle(canvas, idx_pt, 4, WHITE, -1, cv2.LINE_AA)

            lbl = "INDEX [CURSOR]" if cursor_active else "INDEX"
            cv2.putText(canvas, lbl, (idx_pt[0] + 18, idx_pt[1] + 4),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.4, ring_col, 1, cv2.LINE_AA)

            if screen_pos is not None:
                coord_txt = f"Screen: X={screen_pos[0]} Y={screen_pos[1]}"
                cv2.putText(canvas, coord_txt, (idx_pt[0] + 18, idx_pt[1] + 18),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.38, WHITE, 1, cv2.LINE_AA)

        # 5. Highlight Palm Center (Wrist 0 + MCPs 5, 9, 13, 17)
        if is_open_hand and len(lms) >= 21:
            indices = (0, 5, 9, 13, 17)
            palm_px_x = int(sum(lms[i].px for i in indices) / 5.0)
            palm_px_y = int(sum(lms[i].py for i in indices) / 5.0)
            p_col = (0, 255, 120) if "SWIPING" not in scroll_state else (0, 165, 255)
            cv2.circle(canvas, (palm_px_x, palm_px_y), 7, p_col, 2, cv2.LINE_AA)
            cv2.circle(canvas, (palm_px_x, palm_px_y), 3, WHITE, -1, cv2.LINE_AA)
            cv2.putText(canvas, f"PALM [{scroll_state}]", (palm_px_x - 34, palm_px_y + 18),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.35, p_col, 1, cv2.LINE_AA)

        # 6. Draw Hand Bounding Region with HUD Corner Brackets
        if tracking.bbox:
            bx1, by1, bx2, by2 = tracking.bbox
            corner_len = min(22, (bx2 - bx1) // 4, (by2 - by1) // 4)
            # Top-left
            cv2.line(canvas, (bx1, by1), (bx1 + corner_len, by1), CYAN_BRIGHT, 2, cv2.LINE_AA)
            cv2.line(canvas, (bx1, by1), (bx1, by1 + corner_len), CYAN_BRIGHT, 2, cv2.LINE_AA)
            # Top-right
            cv2.line(canvas, (bx2, by1), (bx2 - corner_len, by1), CYAN_BRIGHT, 2, cv2.LINE_AA)
            cv2.line(canvas, (bx2, by1), (bx2, by1 + corner_len), CYAN_BRIGHT, 2, cv2.LINE_AA)
            # Bottom-left
            cv2.line(canvas, (bx1, by2), (bx1 + corner_len, by2), CYAN_BRIGHT, 2, cv2.LINE_AA)
            cv2.line(canvas, (bx1, by2), (bx1, by2 - corner_len), CYAN_BRIGHT, 2, cv2.LINE_AA)
            # Bottom-right
            cv2.line(canvas, (bx2, by2), (bx2 - corner_len, by2), CYAN_BRIGHT, 2, cv2.LINE_AA)
            cv2.line(canvas, (bx2, by2), (bx2, by2 - corner_len), CYAN_BRIGHT, 2, cv2.LINE_AA)

    # 7. Top HUD Telemetry Bar
    hud_bg = np.zeros((32, w, 3), dtype=np.uint8)
    canvas[0:32, 0:w] = cv2.addWeighted(canvas[0:32, 0:w], 0.35, hud_bg, 0.65, 0)
    cv2.line(canvas, (0, 32), (w, 32), CYAN_DIM, 1)

    # Camera & FPS Info
    cam_str = f"CAMERA: {res[0]}x{res[1]} | FPS: {fps:.0f}"
    cv2.putText(canvas, cam_str, (10, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.42, CYAN_BRIGHT, 1, cv2.LINE_AA)

    # Hand status badge
    if tracking.detected:
        if is_open_hand:
            hand_str = f"HAND: OPEN [{scroll_state}]"
            h_col = GREEN
        else:
            hand_str = f"HANDS: {tracking.hands_count} [TRACKED]"
            h_col = GREEN
    else:
        hand_str = "HAND: NOT DETECTED"
        h_col = RED
    cv2.putText(canvas, hand_str, (w - 240, 21), cv2.FONT_HERSHEY_SIMPLEX, 0.42, h_col, 1, cv2.LINE_AA)

    # 8. Bottom Gesture Status Ribbon
    bot_bg = np.zeros((28, w, 3), dtype=np.uint8)
    canvas[h-28:h, 0:w] = cv2.addWeighted(canvas[h-28:h, 0:w], 0.35, bot_bg, 0.65, 0)
    cv2.line(canvas, (0, h-28), (w, h-28), CYAN_DIM, 1)

    g_col = GREEN if ("BENT" in gesture_name or "CLICK" in gesture_name or "SCROLL" in gesture_name or gesture_name == "PINCH") else (CYAN_BRIGHT if ("EXTENDED" in gesture_name or gesture_name == "MOVE" or "OPEN" in gesture_name) else CYAN_DIM)
    g_txt = f"INDEX: CURSOR | GESTURE: {gesture_name}"
    cur_txt = "CURSOR: ACTIVE" if cursor_active else "CURSOR: PAUSED"
    cv2.putText(canvas, g_txt, (12, h - 9), cv2.FONT_HERSHEY_SIMPLEX, 0.42, g_col, 1, cv2.LINE_AA)
    cv2.putText(canvas, cur_txt, (w - 155, h - 9), cv2.FONT_HERSHEY_SIMPLEX, 0.42,
                GREEN if cursor_active else CYAN_DIM, 1, cv2.LINE_AA)

    return canvas

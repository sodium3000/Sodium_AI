"""
hand_control/gestures.py — Gestures: Index Cursor, Thumb Click, Open-Hand Swat Scroll

Control Architecture:
1. INDEX FINGER: Exclusively controls Windows cursor positioning.
   - Index fingertip (landmark 8) coordinates map directly to screen cursor.
   - Index bending/flexion has NO click role.
2. THUMB FINGER: Exclusively controls LEFT CLICK.
   - Thumb extended -> no click.
   - Thumb bent/folded toward palm -> exactly ONE left click after debounce frames.
   - Holding thumb bent -> NO repeated clicks (THUMB_BENT_HOLD).
   - Re-extending thumb -> resets state and rearms for subsequent clicks.
3. PINCH REMOVED:
   - Thumb + index distance has NO role in clicking.
4. ALL FINGERS EXTENDED (OPEN HAND) + VERTICAL SWAT: SCROLL
   - All 5 digits extended -> scroll system armed (READY).
   - Upward hand swat -> SCROLL DOWN (page down).
   - Downward hand swat -> SCROLL UP (page up).
   - Uses palm center (wrist 0 + MCPs 5, 9, 13, 17) for stable displacement/velocity.
   - One swat -> exactly ONE scroll action; holding hand produces zero further scrolling.
   - Scroll amount is proportional to swipe strength, clamped to safe maximum.
   - Cursor movement is stabilized during the swat.
"""

from __future__ import annotations

import enum
import math
import time
from dataclasses import dataclass
from typing import List, Optional, Tuple

from hand_control.tracker import HandTrackingResult, HandLandmark


class ThumbState(str, enum.Enum):
    EXTENDED  = "EXTENDED"
    BENDING   = "BENDING"
    BENT      = "BENT"
    BENT_HOLD = "BENT_HOLD"

    # Aliases for backwards compatibility with earlier tests/interfaces
    RELEASED  = "EXTENDED"
    DETECTED  = "BENT"
    HOLDING   = "BENT_HOLD"


ThumbFingerState = ThumbState
IndexFingerState = ThumbState  # Alias for backward compatibility
PinchState = ThumbState       # Alias for backward compatibility


class ScrollState(str, enum.Enum):
    READY        = "READY"
    SWIPING_UP   = "SWIPING UP"
    SWIPING_DOWN = "SWIPING DOWN"
    COOLDOWN     = "COOLDOWN"


class GestureType(str, enum.Enum):
    NONE        = "NONE"
    EXTENDED    = "THUMB EXTENDED"
    BENDING     = "THUMB BENDING"
    BENT        = "THUMB BENT"
    CLICK       = "CLICK"
    SCROLL_DOWN = "SCROLL DOWN"
    SCROLL_UP   = "SCROLL UP"
    HAND_OPEN   = "HAND OPEN"
    # Backwards compatibility aliases
    MOVE        = "THUMB EXTENDED"
    PINCH       = "THUMB BENT"


@dataclass
class GestureResult:
    gesture: GestureType = GestureType.NONE
    thumb_state: ThumbState = ThumbState.EXTENDED
    index_state: ThumbState = ThumbState.EXTENDED  # backwards-compatibility alias
    pinch_state: ThumbState = ThumbState.EXTENDED  # backwards-compatibility alias
    scroll_state: ScrollState = ScrollState.READY
    action_text: str = "IDLE"
    should_left_click: bool = False
    should_scroll: bool = False
    scroll_clicks: int = 0
    suppress_cursor: bool = False
    is_open_hand: bool = False
    palm_pos_px: Optional[Tuple[float, float]] = None
    palm_pos_norm: Optional[Tuple[float, float]] = None
    vertical_velocity: float = 0.0
    swipe_displacement: float = 0.0
    flexion_ratio: float = 1.0        # normalized thumb-to-palm distance ratio
    thumb_ratio: float = 1.0
    ip_angle: float = 180.0           # thumb IP joint angle (MCP -> IP -> TIP)
    pip_angle: float = 180.0          # backwards-compatibility alias
    index_pos_norm: Optional[Tuple[float, float]] = None
    index_pos_px: Optional[Tuple[int, int]] = None
    pinch_distance_ratio: float = 1.0 # backwards-compatibility alias


def calculate_joint_angle(
    p1: Tuple[float, float],
    vertex: Tuple[float, float],
    p3: Tuple[float, float],
) -> float:
    """
    Computes the 2D joint angle at vertex between vectors (p1 - vertex) and (p3 - vertex)
    in degrees in range [0.0, 180.0].
    Fully rotation- and translation-invariant.
    """
    v1_x = p1[0] - vertex[0]
    v1_y = p1[1] - vertex[1]
    v2_x = p3[0] - vertex[0]
    v2_y = p3[1] - vertex[1]

    m1 = math.hypot(v1_x, v1_y)
    m2 = math.hypot(v2_x, v2_y)

    if m1 < 1e-5 or m2 < 1e-5:
        return 0.0

    dot = v1_x * v2_x + v1_y * v2_y
    cos_val = max(-1.0, min(1.0, dot / (m1 * m2)))
    return math.degrees(math.acos(cos_val))


def calculate_palm_center(landmarks: List[HandLandmark]) -> Tuple[Tuple[float, float], Tuple[float, float]]:
    """
    Computes stable palm center from wrist (0) and knuckle MCPs (5, 9, 13, 17).
    Returns ((norm_x, norm_y), (px_x, px_y)).
    """
    indices = (0, 5, 9, 13, 17)
    norm_x = sum(landmarks[i].x for i in indices) / 5.0
    norm_y = sum(landmarks[i].y for i in indices) / 5.0
    px_x = sum(landmarks[i].px for i in indices) / 5.0
    px_y = sum(landmarks[i].py for i in indices) / 5.0
    return ((norm_x, norm_y), (px_x, px_y))


def is_open_hand(landmarks: List[HandLandmark], ref_scale: float) -> bool:
    """
    Evaluates if all 5 digits (thumb, index, middle, ring, pinky) are clearly extended.
    Returns False for partially open, closed, pointing, or pinching hands.
    """
    if len(landmarks) < 21:
        return False

    # 1. Thumb (2=MCP, 3=IP, 4=TIP, 5=Index MCP)
    t_angle = calculate_joint_angle(
        (landmarks[2].px, landmarks[2].py),
        (landmarks[3].px, landmarks[3].py),
        (landmarks[4].px, landmarks[4].py),
    )
    t_dist = math.hypot(landmarks[4].px - landmarks[5].px, landmarks[4].py - landmarks[5].py) / ref_scale
    if t_angle < 135.0 or t_dist < 0.45:
        return False

    # 2. Four fingers: Index(5), Middle(9), Ring(13), Pinky(17)
    for mcp_idx in (5, 9, 13, 17):
        pip_idx = mcp_idx + 1
        tip_idx = mcp_idx + 3
        angle = calculate_joint_angle(
            (landmarks[mcp_idx].px, landmarks[mcp_idx].py),
            (landmarks[pip_idx].px, landmarks[pip_idx].py),
            (landmarks[tip_idx].px, landmarks[tip_idx].py),
        )
        dist = math.hypot(
            landmarks[tip_idx].px - landmarks[mcp_idx].px,
            landmarks[tip_idx].py - landmarks[mcp_idx].py,
        ) / ref_scale

        min_ang = 125.0 if mcp_idx == 17 else 130.0
        min_dst = 0.38 if mcp_idx == 17 else 0.44
        if angle < min_ang or dist < min_dst:
            return False

    return True


class GestureInterpreter:
    """
    Biomechanical gesture interpreter orchestrating:
    1. Cursor positioning: exclusively driven by index fingertip (landmark 8).
    2. Left clicking: exclusively driven by thumb flexion toward palm.
    3. Vertical Scrolling: driven by full 5-finger open hand vertical swat.
    """

    def __init__(
        self,
        bent_ratio_threshold: float = 0.42,
        extend_ratio_threshold: float = 0.52,
        bent_angle_threshold: float = 130.0,
        extend_angle_threshold: float = 145.0,
        stability_frames: int = 2,
        click_cooldown_sec: float = 0.25,
        min_scroll_displacement: float = 0.28,
        min_scroll_velocity: float = 1.4,
        scroll_window_sec: float = 0.28,
        scroll_cooldown_sec: float = 0.35,
        min_scroll_clicks: int = 3,
        max_scroll_clicks: int = 12,
        **kwargs,  # Gracefully accept legacy kwargs
    ):
        self._bent_ratio = bent_ratio_threshold
        self._extend_ratio = extend_ratio_threshold
        self._bent_angle = bent_angle_threshold
        self._extend_angle = extend_angle_threshold
        self._stability_frames = max(1, stability_frames)
        self._cooldown = click_cooldown_sec

        self._min_scroll_disp = min_scroll_displacement
        self._min_scroll_vel = min_scroll_velocity
        self._scroll_window = scroll_window_sec
        self._scroll_cooldown = scroll_cooldown_sec
        self._min_scroll_clicks = min_scroll_clicks
        self._max_scroll_clicks = max_scroll_clicks

        self._state = ThumbState.EXTENDED
        self._bent_consecutive_frames: int = 0
        self._extend_consecutive_frames: int = 0
        self._last_click_t: float = 0.0
        self._last_action_text: str = "THUMB EXTENDED"

        # Scroll state & tracking history
        self._scroll_state = ScrollState.READY
        self._palm_history: List[Tuple[float, float]] = []  # (timestamp, palm_y_px)
        self._last_scroll_t: float = 0.0

    @property
    def thumb_state(self) -> ThumbState:
        return self._state

    @property
    def scroll_state(self) -> ScrollState:
        return self._scroll_state

    @property
    def index_state(self) -> ThumbState:
        """Backwards compatibility alias for index_state."""
        return self._state

    @property
    def pinch_state(self) -> ThumbState:
        """Backwards compatibility alias for pinch_state."""
        return self._state

    def reset(self) -> None:
        """Resets the state machines when hand is lost or control stopped."""
        self._state = ThumbState.EXTENDED
        self._bent_consecutive_frames = 0
        self._extend_consecutive_frames = 0
        self._last_action_text = "THUMB EXTENDED"
        self._scroll_state = ScrollState.READY
        self._palm_history.clear()

    def update(self, tracking: HandTrackingResult) -> GestureResult:
        """
        Evaluates current hand landmarks and updates gesture state machines according to priority:
        LOST HAND -> OPEN HAND SWAT (SCROLL) -> INDEX CURSOR + THUMB CLICK
        """
        now = time.time()
        res = GestureResult()

        # 1. Lost-hand safety: if hand not detected, pause cursor and reset all state machines
        if not tracking.detected or not tracking.landmarks or len(tracking.landmarks) < 21:
            self.reset()
            res.gesture = GestureType.NONE
            res.thumb_state = ThumbState.EXTENDED
            res.index_state = ThumbState.EXTENDED
            res.pinch_state = ThumbState.EXTENDED
            res.scroll_state = ScrollState.READY
            res.action_text = "CURSOR PAUSED"
            res.should_left_click = False
            res.should_scroll = False
            return res

        lms = tracking.landmarks
        # Index Fingertip: ONLY Cursor Positioning
        tip = tracking.index_tip or (lms[8] if len(lms) > 8 else None)
        if tip is None:
            self.reset()
            res.gesture = GestureType.NONE
            res.thumb_state = ThumbState.EXTENDED
            res.index_state = ThumbState.EXTENDED
            res.pinch_state = ThumbState.EXTENDED
            res.scroll_state = ScrollState.READY
            res.action_text = "CURSOR PAUSED"
            res.should_left_click = False
            res.should_scroll = False
            return res

        # Normalized index fingertip coords for cursor movement
        res.index_pos_norm = (tip.x, tip.y)
        res.index_pos_px = (tip.px, tip.py)

        ref_scale = tracking.hand_size if tracking.hand_size > 10.0 else 180.0

        # Compute stable palm center from wrist 0 and MCPs 5, 9, 13, 17
        palm_norm, palm_px = calculate_palm_center(lms)
        res.palm_pos_norm = palm_norm
        res.palm_pos_px = palm_px

        # Thumb Landmarks: ONLY Left Click Detection
        # 1=CMC, 2=MCP, 3=IP, 4=TIP, 5=Index MCP (stable palm anchor)
        t_tip = tracking.thumb_tip or (lms[4] if len(lms) > 4 else None)
        t_ip = getattr(tracking, "thumb_ip", None) or (lms[3] if len(lms) > 3 else None)
        t_mcp = getattr(tracking, "thumb_mcp", None) or (lms[2] if len(lms) > 2 else None)
        idx_mcp = getattr(tracking, "index_mcp", None) or (lms[5] if len(lms) > 5 else None)

        if t_tip is None or t_ip is None or t_mcp is None or idx_mcp is None:
            self.reset()
            res.gesture = GestureType.EXTENDED
            res.thumb_state = ThumbState.EXTENDED
            res.index_state = ThumbState.EXTENDED
            res.pinch_state = ThumbState.EXTENDED
            res.scroll_state = ScrollState.READY
            res.action_text = "THUMB EXTENDED"
            res.should_left_click = False
            res.should_scroll = False
            return res

        # Normalized thumb-tip distance relative to palm/hand scale
        dist_tip_idx_mcp = math.hypot(t_tip.px - idx_mcp.px, t_tip.py - idx_mcp.py)
        ratio = dist_tip_idx_mcp / ref_scale
        res.flexion_ratio = round(ratio, 3)
        res.thumb_ratio = res.flexion_ratio
        res.pinch_distance_ratio = res.flexion_ratio

        # Thumb IP joint angle (MCP 2 -> IP 3 -> TIP 4)
        ip_angle = calculate_joint_angle((t_mcp.px, t_mcp.py), (t_ip.px, t_ip.py), (t_tip.px, t_tip.py))
        res.ip_angle = round(ip_angle, 1)
        res.pip_angle = res.ip_angle

        # Check for open hand (all 5 digits extended)
        open_hand = is_open_hand(lms, ref_scale)
        res.is_open_hand = open_hand

        # -------------------------------------------------------------
        # 2. GESTURE PRIORITY: OPEN HAND SWIPE -> SCROLL
        # -------------------------------------------------------------
        if not open_hand:
            # Partially closed, pointing, or pinching hand -> scroll deactivates immediately
            self._palm_history.clear()
            if self._scroll_state == ScrollState.COOLDOWN:
                if now - self._last_scroll_t >= self._scroll_cooldown:
                    self._scroll_state = ScrollState.READY
            res.scroll_state = self._scroll_state
        else:
            # Open hand: check cooldown recovery
            if self._scroll_state == ScrollState.COOLDOWN:
                if now - self._last_scroll_t >= self._scroll_cooldown:
                    self._scroll_state = ScrollState.READY
                    self._palm_history.clear()
                else:
                    res.scroll_state = ScrollState.COOLDOWN

            # Track palm center vertical position over short window
            self._palm_history.append((now, palm_px[1]))
            self._palm_history = [pt for pt in self._palm_history if now - pt[0] <= self._scroll_window]

            if self._scroll_state == ScrollState.READY and len(self._palm_history) >= 2:
                start_t, start_y = self._palm_history[0]
                dt = now - start_t
                if dt >= 0.03:
                    dy = palm_px[1] - start_y
                    disp_ratio = dy / ref_scale
                    velocity_ratio = disp_ratio / dt
                    res.vertical_velocity = round(velocity_ratio, 2)
                    res.swipe_displacement = round(disp_ratio, 3)

                    # Hand moves UP (dy < 0) -> SCROLL DOWN
                    if disp_ratio <= -self._min_scroll_disp and velocity_ratio <= -self._min_scroll_vel:
                        strength = min(1.0, max(0.0, (abs(disp_ratio) - self._min_scroll_disp) / 0.42))
                        clicks = int(round(self._min_scroll_clicks + strength * (self._max_scroll_clicks - self._min_scroll_clicks)))
                        res.should_scroll = True
                        res.scroll_clicks = -clicks  # negative = scroll page DOWN
                        res.scroll_state = ScrollState.SWIPING_UP
                        self._scroll_state = ScrollState.COOLDOWN
                        self._last_scroll_t = now
                        self._palm_history.clear()
                        res.suppress_cursor = True
                        res.gesture = GestureType.SCROLL_DOWN
                        res.action_text = "ACTION: SCROLL DOWN"
                        self._last_action_text = res.action_text
                        res.thumb_state = ThumbState.EXTENDED
                        res.index_state = ThumbState.EXTENDED
                        res.pinch_state = ThumbState.EXTENDED
                        return res

                    # Hand moves DOWN (dy > 0) -> SCROLL UP
                    elif disp_ratio >= self._min_scroll_disp and velocity_ratio >= self._min_scroll_vel:
                        strength = min(1.0, max(0.0, (abs(disp_ratio) - self._min_scroll_disp) / 0.42))
                        clicks = int(round(self._min_scroll_clicks + strength * (self._max_scroll_clicks - self._min_scroll_clicks)))
                        res.should_scroll = True
                        res.scroll_clicks = clicks  # positive = scroll page UP
                        res.scroll_state = ScrollState.SWIPING_DOWN
                        self._scroll_state = ScrollState.COOLDOWN
                        self._last_scroll_t = now
                        self._palm_history.clear()
                        res.suppress_cursor = True
                        res.gesture = GestureType.SCROLL_UP
                        res.action_text = "ACTION: SCROLL UP"
                        self._last_action_text = res.action_text
                        res.thumb_state = ThumbState.EXTENDED
                        res.index_state = ThumbState.EXTENDED
                        res.pinch_state = ThumbState.EXTENDED
                        return res

            res.scroll_state = self._scroll_state

        # -------------------------------------------------------------
        # 3. GESTURE PRIORITY: INDEX CURSOR + THUMB CLICK
        # -------------------------------------------------------------
        is_bent = (ratio <= self._bent_ratio and ip_angle <= self._bent_angle)
        is_extended = (ratio >= self._extend_ratio and ip_angle >= self._extend_angle)

        if self._state == ThumbState.EXTENDED:
            if is_bent:
                self._bent_consecutive_frames += 1
                self._extend_consecutive_frames = 0
                cooldown_ok = (now - self._last_click_t) >= self._cooldown

                if self._bent_consecutive_frames >= self._stability_frames and cooldown_ok:
                    self._state = ThumbState.BENT
                    self._last_click_t = now
                    self._last_action_text = "ACTION: LEFT CLICK"
                    res.gesture = GestureType.CLICK
                    res.should_left_click = True
                else:
                    self._last_action_text = "THUMB BENDING"
                    res.gesture = GestureType.BENDING
                    res.should_left_click = False
            else:
                self._bent_consecutive_frames = 0
                if is_extended:
                    self._extend_consecutive_frames += 1
                res.gesture = GestureType.HAND_OPEN if open_hand else GestureType.EXTENDED
                self._last_action_text = "HAND OPEN" if open_hand else "THUMB EXTENDED"
                res.action_text = self._last_action_text
                res.should_left_click = False

        elif self._state == ThumbState.BENT:
            if is_extended:
                self._state = ThumbState.EXTENDED
                self._bent_consecutive_frames = 0
                self._extend_consecutive_frames = 0
                self._last_action_text = "HAND OPEN" if open_hand else "THUMB EXTENDED"
                res.gesture = GestureType.HAND_OPEN if open_hand else GestureType.EXTENDED
            else:
                self._state = ThumbState.BENT_HOLD
                self._bent_consecutive_frames = 0
                self._extend_consecutive_frames = 0
                self._last_action_text = "THUMB BENT"
                res.gesture = GestureType.BENT
            res.should_left_click = False

        elif self._state == ThumbState.BENT_HOLD:
            res.should_left_click = False
            if is_extended:
                self._state = ThumbState.EXTENDED
                self._bent_consecutive_frames = 0
                self._extend_consecutive_frames = 0
                self._last_action_text = "HAND OPEN" if open_hand else "THUMB EXTENDED"
                res.gesture = GestureType.HAND_OPEN if open_hand else GestureType.EXTENDED
            else:
                res.gesture = GestureType.BENT
                res.action_text = "THUMB BENT"

        res.thumb_state = self._state
        res.index_state = self._state
        res.pinch_state = self._state
        res.action_text = self._last_action_text
        return res

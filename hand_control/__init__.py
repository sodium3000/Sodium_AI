"""
hand_control package — Vision-based Hand Control Interface for JARVIS HUD
"""

from hand_control.camera import CameraManager, get_configured_camera_index
from hand_control.tracker import HandTracker, HandTrackingResult, render_hand_hud
from hand_control.gestures import (
    GestureInterpreter,
    GestureResult,
    GestureType,
    PinchState,
    IndexFingerState,
    ThumbState,
    ThumbFingerState,
    ScrollState,
)
from hand_control.mouse import MouseController
from hand_control.controller import HandControlController
from hand_control.panel import HandControlPanel, _HandControlBridge

__all__ = [
    "CameraManager",
    "get_configured_camera_index",
    "HandTracker",
    "HandTrackingResult",
    "render_hand_hud",
    "GestureInterpreter",
    "GestureResult",
    "GestureType",
    "PinchState",
    "IndexFingerState",
    "ThumbState",
    "ThumbFingerState",
    "ScrollState",
    "MouseController",
    "HandControlController",
    "HandControlPanel",
    "_HandControlBridge",
]

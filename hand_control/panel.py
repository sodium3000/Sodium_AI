"""
hand_control/panel.py — PyQt6 Hand Control Interface Panel

Provides the integrated live webcam preview with skeleton overlays,
real-time diagnostic telemetry sidebar, and prominent stop controls.
"""

from __future__ import annotations

import platform
from typing import Callable, Dict, Optional
import cv2
import numpy as np

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QImage, QPixmap
from PyQt6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy,
    QVBoxLayout, QWidget,
)

_OS = platform.system()
_UI_FONT_FAMILY = (
    "Segoe UI" if _OS == "Windows"
    else ("SF Pro Display" if _OS == "Darwin" else "Inter")
)
_MONO_FONT_FAMILY = (
    "Consolas" if _OS == "Windows"
    else ("Menlo" if _OS == "Darwin" else "DejaVu Sans Mono")
)

_DEFAULT_PALETTE: Dict[str, str] = {
    "NAME":       "dark",
    "BG":         "#0a0b10",
    "SURFACE":    "#12131c",
    "PANEL":      "#151722",
    "PANEL2":     "#1b1e2c",
    "BORDER":     "#25293b",
    "BORDER_B":   "#373d57",
    "PRI":        "#818cf8",
    "PRI_DIM":    "#6366f1",
    "PRI_GHO":    "#1b1d36",
    "ACC":        "#38bdf8",
    "ACC2":       "#c084fc",
    "GREEN":      "#10b981",
    "GREEN_BG":   "#09261d",
    "RED":        "#f43f5e",
    "RED_BG":     "#2b0f17",
    "TEXT":       "#f1f5f9",
    "TEXT_MED":   "#94a3b8",
    "TEXT_DIM":   "#64748b",
    "WHITE":      "#ffffff",
}


def _ui_font(size: int, bold: bool = False) -> QFont:
    f = QFont(_UI_FONT_FAMILY, size)
    if bold:
        f.setWeight(QFont.Weight.DemiBold)
    return f


def _mono_font(size: int, bold: bool = False) -> QFont:
    f = QFont(_MONO_FONT_FAMILY, size)
    if bold:
        f.setWeight(QFont.Weight.Bold)
    return f


class _HandControlBridge(QObject):
    """Thread-safe Qt signal bridge for worker-to-GUI dispatch."""
    frame_ready = pyqtSignal(np.ndarray)
    status_updated = pyqtSignal(dict)
    log_message = pyqtSignal(str)


class HandControlPanel(QWidget):
    """
    Integrated Hand Control Panel displayed in the central HUD area.
    Contains the live camera preview with CV overlays and the telemetry status panel.
    """

    def __init__(self, parent: Optional[QWidget] = None, on_stop: Optional[Callable[[], None]] = None):
        super().__init__(parent)
        self.on_stop = on_stop
        self.bridge = _HandControlBridge()
        self._pal: Dict[str, str] = dict(_DEFAULT_PALETTE)
        self._last_status: Optional[Dict] = None

        self.bridge.frame_ready.connect(self.update_frame)
        self.bridge.status_updated.connect(self.update_status)

        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._build_ui()
        self.apply_theme(self._pal)

    def _build_ui(self) -> None:
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(12, 10, 12, 10)
        main_layout.setSpacing(10)

        # 1. Header Bar
        self._header = QWidget()
        self._header.setFixedHeight(40)
        h_lay = QHBoxLayout(self._header)
        h_lay.setContentsMargins(12, 0, 12, 0)

        self._title_lbl = QLabel("◈  SODIUM VISION  //  HAND CONTROL")
        self._title_lbl.setFont(_ui_font(9, bold=True))
        h_lay.addWidget(self._title_lbl)

        h_lay.addStretch()

        self._phase_badge = QLabel("INITIALIZING...")
        self._phase_badge.setFixedHeight(24)
        self._phase_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._phase_badge.setFont(_mono_font(8, bold=True))
        h_lay.addWidget(self._phase_badge, alignment=Qt.AlignmentFlag.AlignVCenter)

        h_lay.addSpacing(10)

        self._stop_top_btn = QPushButton("✕ STOP")
        self._stop_top_btn.setFixedSize(72, 26)
        self._stop_top_btn.setFont(_ui_font(8, bold=True))
        self._stop_top_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if self.on_stop:
            self._stop_top_btn.clicked.connect(self.on_stop)
        h_lay.addWidget(self._stop_top_btn)

        main_layout.addWidget(self._header)

        # 2. Content Row (Camera View + Diagnostics Panel)
        content_row = QHBoxLayout()
        content_row.setContentsMargins(0, 0, 0, 0)
        content_row.setSpacing(10)

        # Camera Display Viewport
        self._cam_view = QLabel("CONNECTING TO WEBCAM...")
        self._cam_view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cam_view.setFont(_mono_font(10, bold=True))
        self._cam_view.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._cam_view.setMinimumSize(280, 240)
        content_row.addWidget(self._cam_view, stretch=4)

        # Diagnostic Status Panel
        self._diag_panel = self._build_diag_panel()
        content_row.addWidget(self._diag_panel, stretch=0)

        main_layout.addLayout(content_row, stretch=1)

    def _build_diag_panel(self) -> QWidget:
        panel = QWidget()
        panel.setFixedWidth(244)
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(6)

        # Title
        self._diag_hdr = QLabel("HAND TELEMETRY")
        self._diag_hdr.setFont(_ui_font(9, bold=True))
        lay.addWidget(self._diag_hdr)

        self._diag_sep = QFrame()
        self._diag_sep.setFrameShape(QFrame.Shape.HLine)
        lay.addWidget(self._diag_sep)

        # Status field rows
        self._status_labels: Dict[str, QLabel] = {}
        self._key_labels: list[QLabel] = []

        fields = [
            ("Camera", "ACTIVE"),
            ("Hand", "NOT DETECTED"),
            ("Hands", "0"),
            ("Index", "CURSOR"),
            ("Thumb", "EXTENDED"),
            ("Gesture", "NONE"),
            ("Cursor", "PAUSED"),
            ("Click", "READY"),
            ("Scroll", "READY"),
            ("FPS", "--"),
            ("Screen", "--"),
        ]

        for key, initial_val in fields:
            row = QHBoxLayout()
            row.setContentsMargins(0, 0, 0, 0)
            k_lbl = QLabel(f"{key}:")
            k_lbl.setFont(_ui_font(8))
            self._key_labels.append(k_lbl)
            row.addWidget(k_lbl)

            v_lbl = QLabel(initial_val)
            v_lbl.setFont(_mono_font(8, bold=True))
            v_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
            row.addWidget(v_lbl)
            self._status_labels[key] = v_lbl
            lay.addLayout(row)

        lay.addSpacing(6)

        # Live Action Badge
        self._action_badge = QLabel("INITIALIZING")
        self._action_badge.setFont(_mono_font(8, bold=True))
        self._action_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._action_badge.setFixedHeight(28)
        lay.addWidget(self._action_badge)

        lay.addStretch()

        # Stop Button
        self._stop_btn = QPushButton("🛑  STOP HAND CONTROL")
        self._stop_btn.setFixedHeight(36)
        self._stop_btn.setFont(_ui_font(8, bold=True))
        self._stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        if self.on_stop:
            self._stop_btn.clicked.connect(self.on_stop)
        lay.addWidget(self._stop_btn)

        return panel

    def apply_theme(self, palette: Dict[str, str]) -> None:
        self._pal = dict(_DEFAULT_PALETTE)
        self._pal.update(palette)
        p = self._pal

        self.setStyleSheet(f"""
            HandControlPanel {{
                background: {p["BG"]};
                border: none;
            }}
        """)
        self._header.setStyleSheet(f"""
            QWidget {{
                background: {p["SURFACE"]};
                border: 1px solid {p["BORDER"]};
                border-radius: 8px;
            }}
        """)
        self._title_lbl.setStyleSheet(f"color: {p['PRI']}; background: transparent; border: none;")

        self._stop_top_btn.setStyleSheet(f"""
            QPushButton {{
                background: {p["RED_BG"]}; color: {p["RED"]};
                border: 1px solid {p["RED"]}; border-radius: 6px;
            }}
            QPushButton:hover {{ background: {p["RED"]}; color: #ffffff; }}
        """)

        self._cam_view.setStyleSheet(f"""
            QLabel {{
                background: {p["PANEL2"]};
                color: {p["TEXT_MED"]};
                border: 1px solid {p["BORDER"]};
                border-radius: 10px;
            }}
        """)

        self._diag_panel.setStyleSheet(f"""
            QWidget {{
                background: {p["SURFACE"]};
                border: 1px solid {p["BORDER"]};
                border-radius: 10px;
            }}
        """)
        self._diag_hdr.setStyleSheet(f"color: {p['PRI']}; background: transparent; border: none;")
        self._diag_sep.setStyleSheet(f"color: {p['BORDER']}; background: {p['BORDER']}; max-height: 1px;")

        for k_lbl in self._key_labels:
            k_lbl.setStyleSheet(f"color: {p['TEXT_MED']}; background: transparent; border: none;")
        for v_lbl in self._status_labels.values():
            v_lbl.setStyleSheet(f"color: {p['TEXT']}; background: transparent; border: none;")

        self._stop_btn.setStyleSheet(f"""
            QPushButton {{
                background: {p["RED_BG"]}; color: {p["RED"]};
                border: 1px solid {p["RED"]}; border-radius: 8px;
            }}
            QPushButton:hover {{
                background: {p["RED"]}; color: #ffffff;
            }}
        """)

        if self._last_status is not None:
            self.update_status(self._last_status)
        else:
            self._phase_badge.setStyleSheet(
                f"color: {p['ACC2']}; background: {p['PANEL2']}; padding: 3px 10px; "
                f"border: 1px solid {p['ACC2']}; border-radius: 10px;"
            )
            self._action_badge.setStyleSheet(f"""
                QLabel {{
                    background: {p["PRI_GHO"]}; color: {p["PRI"]};
                    border: 1px solid {p["PRI_DIM"]}; border-radius: 7px;
                }}
            """)

    def update_frame(self, frame_bgr: np.ndarray) -> None:
        """Receives processed BGR frame with HUD overlays and updates viewport."""
        if frame_bgr is None:
            return

        h, w, ch = frame_bgr.shape
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        bytes_per_line = ch * w
        q_img = QImage(rgb.data, w, h, bytes_per_line, QImage.Format.Format_RGB888)

        pix = QPixmap.fromImage(q_img)

        view_size = self._cam_view.size()
        scaled = pix.scaled(
            view_size,
            Qt.AspectRatioMode.KeepAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self._cam_view.setPixmap(scaled)

    def update_status(self, data: Dict) -> None:
        """Updates diagnostic metrics in real time from controller telemetry."""
        self._last_status = data
        p = self._pal

        cam_st = data.get("camera_status", "OFFLINE")
        cam_col = p["GREEN"] if cam_st == "ACTIVE" else p["RED"]
        self._set_field("Camera", cam_st, cam_col)

        hand_st = data.get("hand_status", "NOT DETECTED")
        if hand_st == "DETECTED" and data.get("is_open_hand"):
            hand_val = "OPEN"
            hand_col = p["GREEN"]
        else:
            hand_val = hand_st
            hand_col = p["GREEN"] if hand_st == "DETECTED" else p["RED"]
        self._set_field("Hand", hand_val, hand_col)

        count = data.get("hands_count", 0)
        self._set_field("Hands", str(count), p["TEXT"])

        idx_st = data.get("index_status", "NOT DETECTED")
        idx_val = "CURSOR" if idx_st == "DETECTED" else "NOT DETECTED"
        self._set_field("Index", idx_val, p["GREEN"] if idx_st == "DETECTED" else p["TEXT_DIM"])

        thumb_st = data.get("thumb_state", data.get("index_state", "EXTENDED"))
        thumb_col = p["GREEN"] if ("BENT" in thumb_st or "CLICK" in thumb_st) else (p["ACC2"] if "BENDING" in thumb_st else p["TEXT_DIM"])
        self._set_field("Thumb", thumb_st, thumb_col)

        gest = data.get("gesture", "NONE")
        gest_col = p["GREEN"] if ("BENT" in gest or "CLICK" in gest or "SCROLL" in gest or gest == "PINCH") else (p["PRI"] if ("EXTENDED" in gest or gest == "MOVE" or "OPEN" in gest) else p["TEXT_DIM"])
        self._set_field("Gesture", gest, gest_col)

        cur_st = data.get("cursor_status", "PAUSED")
        cur_col = p["GREEN"] if cur_st == "ACTIVE" else p["TEXT_DIM"]
        self._set_field("Cursor", cur_st, cur_col)

        click_st = data.get("click_status", "READY")
        click_col = p["GREEN"] if click_st == "READY" else (p["ACC"] if click_st == "CLICKING" else p["ACC2"])
        self._set_field("Click", click_st, click_col)

        scroll_st = data.get("scroll_state", "READY")
        scroll_col = p["GREEN"] if scroll_st == "READY" else (p["ACC"] if "SWIPING" in scroll_st else p["ACC2"])
        self._set_field("Scroll", scroll_st, scroll_col)

        if "Index Bend" in self._status_labels:
            self._set_field("Index Bend", thumb_st, thumb_col)

        fps_val = data.get("fps", 0.0)
        self._set_field("FPS", f"{fps_val:.0f}", p["PRI"])

        screen_pos = data.get("screen_pos")
        if screen_pos:
            self._set_field("Screen", f"{screen_pos[0]},{screen_pos[1]}", p["TEXT"])
        else:
            self._set_field("Screen", "--", p["TEXT_DIM"])

        state = data.get("state", "INITIALIZING")
        if state == "INITIALIZING":
            self._phase_badge.setText("INITIALIZING...")
            self._phase_badge.setStyleSheet(
                f"color: {p['ACC2']}; background: {p['PANEL2']}; padding: 3px 10px; "
                f"border: 1px solid {p['ACC2']}; border-radius: 10px;"
            )
            self._action_badge.setText("WAITING FOR HAND")
            self._action_badge.setStyleSheet(
                f"background: {p['PANEL2']}; color: {p['ACC2']}; "
                f"border: 1px solid {p['ACC2']}; border-radius: 7px;"
            )
        elif state == "COUNTDOWN":
            cd = data.get("countdown", 3)
            self._phase_badge.setText(f"ACTIVATING IN {cd}s")
            self._phase_badge.setStyleSheet(
                f"color: {p['ACC']}; background: {p['PANEL2']}; padding: 3px 10px; "
                f"border: 1px solid {p['ACC']}; border-radius: 10px;"
            )
            self._action_badge.setText(f"STARTING IN: {cd}")
            self._action_badge.setStyleSheet(
                f"background: {p['PANEL2']}; color: {p['ACC']}; "
                f"border: 1px solid {p['ACC']}; border-radius: 7px;"
            )
        elif state == "ACTIVE":
            self._phase_badge.setText("● HAND CONTROL ACTIVE")
            self._phase_badge.setStyleSheet(
                f"color: {p['GREEN']}; background: {p['GREEN_BG']}; padding: 3px 10px; "
                f"border: 1px solid {p['GREEN']}; border-radius: 10px;"
            )
            act_txt = data.get("action_text", "ACTIVE")
            is_click = "CLICK" in act_txt
            is_scroll = "SCROLL" in act_txt
            self._action_badge.setText(act_txt)
            if is_click:
                self._action_badge.setStyleSheet(
                    f"background: {p['PANEL2']}; color: {p['ACC']}; "
                    f"border: 1px solid {p['ACC']}; border-radius: 7px;"
                )
            elif is_scroll:
                self._action_badge.setStyleSheet(
                    f"background: {p['GREEN_BG']}; color: {p['GREEN']}; "
                    f"border: 1px solid {p['GREEN']}; border-radius: 7px;"
                )
            else:
                self._action_badge.setStyleSheet(
                    f"background: {p['PRI_GHO']}; color: {p['PRI']}; "
                    f"border: 1px solid {p['PRI_DIM']}; border-radius: 7px;"
                )

    def _set_field(self, key: str, val: str, color: Optional[str] = None) -> None:
        lbl = self._status_labels.get(key)
        if lbl:
            lbl.setText(val)
            col = color or self._pal["TEXT"]
            lbl.setStyleSheet(f"color: {col}; background: transparent; border: none;")

from __future__ import annotations

import json
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from PyQt6.QtCore import (
    QPointF, QRectF, Qt, QTimer, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QDragEnterEvent, QDropEvent, QFont,
    QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap,
    QRadialGradient, QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication, QFileDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QLineEdit, QMainWindow, QPushButton, QSizePolicy, QStackedWidget,
    QTextEdit, QVBoxLayout, QWidget,
)

try:
    from hand_control import HandControlPanel, HandControlController
    _HAND_CONTROL_AVAILABLE = True
except Exception as _hc_err:
    _HAND_CONTROL_AVAILABLE = False
    print(f"[UI] Hand control module unavailable: {_hc_err}")


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent


BASE_DIR   = _base_dir()
CONFIG_DIR = BASE_DIR / "config"
API_FILE   = CONFIG_DIR / "api_keys.json"

from config import get_assistant_name, set_assistant_name, get_theme, set_theme


def _format_assistant_title(name: str) -> str:
    clean = (name or "").strip()
    if not clean:
        return "SODIUM AI"
    upper = clean.upper().replace(".", "")
    if upper == "SODIUM":
        return "SODIUM AI"
    return clean.upper()


def _format_orb_label(name: str) -> str:
    clean = (name or "").strip()
    if not clean:
        return "SODIUM"
    return clean.upper().replace(".", "")


def _get_assistant_subtitle(name: str) -> str:
    n = (name or "").strip().upper().replace(".", "")
    if n in ("SODIUM", "SODIUM AI", ""):
        return "Autonomous Intelligence Workspace"
    return f"{name.strip().upper()} Autonomous Workspace"


_DEFAULT_W, _DEFAULT_H = 1160, 760
_MIN_W,     _MIN_H     = 920,  620
_RAIL_W = 68

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"

_UI_FONT_FAMILY = (
    "Segoe UI" if _OS == "Windows"
    else ("SF Pro Display" if _OS == "Darwin" else "Inter")
)
_MONO_FONT_FAMILY = (
    "Consolas" if _OS == "Windows"
    else ("Menlo" if _OS == "Darwin" else "DejaVu Sans Mono")
)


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


# ── Signature SODIUM AI Theme Palettes (Obsidian Indigo / Alabaster Indigo) ──
THEMES: dict[str, dict[str, str]] = {
    "dark": {
        "NAME":         "dark",
        "BG":           "#0a0b10",
        "BG_RADIAL":    "#131522",
        "RAIL":         "#0d0e15",
        "SURFACE":      "#12131c",
        "PANEL":        "#151722",
        "PANEL2":       "#1b1e2c",
        "CARD_HOVER":   "#232738",
        "INPUT_BG":     "#10121b",
        "BORDER":       "#25293b",
        "BORDER_B":     "#373d57",
        "BORDER_A":     "#2c3147",
        "PRI":          "#818cf8",   # Luminous Indigo
        "PRI_DIM":      "#6366f1",
        "PRI_SOFT":     "#a5b4fc",
        "PRI_GHO":      "#1b1d36",
        "ACC":          "#38bdf8",   # Electric Sky
        "ACC2":         "#c084fc",   # Soft Orchid
        "CYAN":         "#38bdf8",
        "GREEN":        "#10b981",
        "GREEN_D":      "#059669",
        "GREEN_BG":     "#09261d",
        "RED":          "#f43f5e",
        "RED_BG":       "#2b0f17",
        "MUTED_C":      "#fb7185",
        "TEMP":         "#f472b6",
        "TEXT":         "#f1f5f9",
        "TEXT_DIM":     "#64748b",
        "TEXT_MED":     "#94a3b8",
        "WHITE":        "#ffffff",
        "ON_PRI":       "#ffffff",
        "DARK":         "#12131c",
        "BAR_BG":       "#222638",
        "ORB_CORE":     "#e0e7ff",
        "ORB_MID":      "#6366f1",
        "ORB_EDGE":     "#1e1b4b",
        "OVERLAY_BG":   "rgba(18, 19, 28, 250)",
    },
    "light": {
        "NAME":         "light",
        "BG":           "#f3f4f8",
        "BG_RADIAL":    "#ffffff",
        "RAIL":         "#eceef5",
        "SURFACE":      "#ffffff",
        "PANEL":        "#ffffff",
        "PANEL2":       "#f6f7fb",
        "CARD_HOVER":   "#eceff7",
        "INPUT_BG":     "#f6f7fb",
        "BORDER":       "#dfe3ee",
        "BORDER_B":     "#c3cadb",
        "BORDER_A":     "#d4d9e7",
        "PRI":          "#4f46e5",   # Royal Indigo
        "PRI_DIM":      "#4338ca",
        "PRI_SOFT":     "#6366f1",
        "PRI_GHO":      "#eef2ff",
        "ACC":          "#0284c7",   # Deep Sky
        "ACC2":         "#9333ea",   # Vivid Violet
        "CYAN":         "#0284c7",
        "GREEN":        "#059669",
        "GREEN_D":      "#047857",
        "GREEN_BG":     "#dcfce7",
        "RED":          "#e11d48",
        "RED_BG":       "#ffe4e6",
        "MUTED_C":      "#e11d48",
        "TEMP":         "#db2777",
        "TEXT":         "#0f172a",
        "TEXT_DIM":     "#64748b",
        "TEXT_MED":     "#475569",
        "WHITE":        "#0f172a",
        "ON_PRI":       "#ffffff",
        "DARK":         "#ffffff",
        "BAR_BG":       "#e2e6f0",
        "ORB_CORE":     "#eef2ff",
        "ORB_MID":      "#6366f1",
        "ORB_EDGE":     "#3730a3",
        "OVERLAY_BG":   "rgba(255, 255, 255, 252)",
    },
}


class C:
    NAME       = "dark"
    BG         = THEMES["dark"]["BG"]
    BG_RADIAL  = THEMES["dark"]["BG_RADIAL"]
    RAIL       = THEMES["dark"]["RAIL"]
    SURFACE    = THEMES["dark"]["SURFACE"]
    PANEL      = THEMES["dark"]["PANEL"]
    PANEL2     = THEMES["dark"]["PANEL2"]
    CARD_HOVER = THEMES["dark"]["CARD_HOVER"]
    INPUT_BG   = THEMES["dark"]["INPUT_BG"]
    BORDER     = THEMES["dark"]["BORDER"]
    BORDER_B   = THEMES["dark"]["BORDER_B"]
    BORDER_A   = THEMES["dark"]["BORDER_A"]
    PRI        = THEMES["dark"]["PRI"]
    PRI_DIM    = THEMES["dark"]["PRI_DIM"]
    PRI_SOFT   = THEMES["dark"]["PRI_SOFT"]
    PRI_GHO    = THEMES["dark"]["PRI_GHO"]
    ACC        = THEMES["dark"]["ACC"]
    ACC2       = THEMES["dark"]["ACC2"]
    CYAN       = THEMES["dark"]["CYAN"]
    GREEN      = THEMES["dark"]["GREEN"]
    GREEN_D    = THEMES["dark"]["GREEN_D"]
    GREEN_BG   = THEMES["dark"]["GREEN_BG"]
    RED        = THEMES["dark"]["RED"]
    RED_BG     = THEMES["dark"]["RED_BG"]
    MUTED_C    = THEMES["dark"]["MUTED_C"]
    TEMP       = THEMES["dark"]["TEMP"]
    TEXT       = THEMES["dark"]["TEXT"]
    TEXT_DIM   = THEMES["dark"]["TEXT_DIM"]
    TEXT_MED   = THEMES["dark"]["TEXT_MED"]
    WHITE      = THEMES["dark"]["WHITE"]
    ON_PRI     = THEMES["dark"]["ON_PRI"]
    DARK       = THEMES["dark"]["DARK"]
    BAR_BG     = THEMES["dark"]["BAR_BG"]
    ORB_CORE   = THEMES["dark"]["ORB_CORE"]
    ORB_MID    = THEMES["dark"]["ORB_MID"]
    ORB_EDGE   = THEMES["dark"]["ORB_EDGE"]
    OVERLAY_BG = THEMES["dark"]["OVERLAY_BG"]

    @classmethod
    def apply(cls, theme_name: str) -> dict[str, str]:
        pal = THEMES.get(theme_name, THEMES["dark"])
        for k, v in pal.items():
            setattr(cls, k, v)
        return pal


def qcol(h: str, a: int = 255) -> QColor:
    c = QColor(h)
    c.setAlpha(max(0, min(255, a)))
    return c


class _SysMetrics:
    def __init__(self):
        self.cpu  = 0.0
        self.mem  = 0.0
        self.net  = 0.0
        self.gpu  = -1.0
        self.tmp  = -1.0
        self._lock = threading.Lock()
        self._last_net = psutil.net_io_counters()
        self._last_net_t = time.time()
        self._running = True
        t = threading.Thread(target=self._loop, daemon=True)
        t.start()

    def _loop(self):
        while self._running:
            try:
                self._update()
            except Exception:
                pass
            time.sleep(1.5)

    def _update(self):
        cpu = psutil.cpu_percent(interval=None)
        mem = psutil.virtual_memory().percent

        nc  = psutil.net_io_counters()
        now = time.time()
        dt  = now - self._last_net_t
        if dt > 0:
            sent = (nc.bytes_sent - self._last_net.bytes_sent) / dt
            recv = (nc.bytes_recv - self._last_net.bytes_recv) / dt
            net  = (sent + recv) / (1024 * 1024)
        else:
            net = 0.0
        self._last_net   = nc
        self._last_net_t = now

        gpu = self._get_gpu()
        tmp = self._get_temp()

        with self._lock:
            self.cpu = cpu
            self.mem = mem
            self.net = net
            self.gpu = gpu
            self.tmp = tmp

    def _get_gpu(self) -> float:
        try:
            r = subprocess.run(
                ["nvidia-smi", "--query-gpu=utilization.gpu",
                 "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=2
            )
            if r.returncode == 0:
                vals = [float(v.strip()) for v in r.stdout.strip().split("\n") if v.strip()]
                if vals:
                    return sum(vals) / len(vals)
        except Exception:
            pass

        if _OS == "Linux":
            try:
                r = subprocess.run(
                    ["rocm-smi", "--showuse", "--csv"],
                    capture_output=True, text=True, timeout=2
                )
                if r.returncode == 0:
                    for line in r.stdout.strip().split("\n"):
                        parts = line.split(",")
                        if len(parts) >= 2:
                            try:
                                return float(parts[1].strip().replace("%", ""))
                            except ValueError:
                                pass
            except Exception:
                pass

            try:
                r = subprocess.run(
                    ["intel_gpu_top", "-J", "-s", "500"],
                    capture_output=True, text=True, timeout=1
                )
                if r.returncode == 0 and "Render/3D" in r.stdout:
                    import re
                    m = re.search(r'"busy":\s*([\d.]+)', r.stdout)
                    if m:
                        return float(m.group(1))
            except Exception:
                pass

        if _OS == "Darwin":
            try:
                r = subprocess.run(
                    ["sudo", "-n", "powermetrics", "-n", "1", "-i", "500",
                     "--samplers", "gpu_power"],
                    capture_output=True, text=True, timeout=2
                )
                if r.returncode == 0 and "GPU" in r.stdout:
                    import re
                    m = re.search(r'GPU\s+Active:\s+([\d.]+)%', r.stdout)
                    if m:
                        return float(m.group(1))
            except Exception:
                pass

        return -1.0

    def _get_temp(self) -> float:
        try:
            temps = psutil.sensors_temperatures()
            candidates = ["coretemp", "k10temp", "cpu_thermal", "acpitz",
                          "cpu-thermal", "zenpower", "it8688"]
            for name in candidates:
                if name in temps:
                    entries = temps[name]
                    if entries:
                        return entries[0].current
            for entries in temps.values():
                if entries:
                    return entries[0].current
        except Exception:
            pass

        if _OS == "Darwin":
            try:
                r = subprocess.run(
                    ["osx-cpu-temp"], capture_output=True, text=True, timeout=2
                )
                if r.returncode == 0:
                    import re
                    m = re.search(r"([\d.]+)", r.stdout)
                    if m:
                        return float(m.group(1))
            except Exception:
                pass

        if _OS == "Windows":
            try:
                r = subprocess.run(
                    ["powershell", "-Command",
                     "(Get-WmiObject MSAcpi_ThermalZoneTemperature -Namespace root/wmi).CurrentTemperature"],
                    capture_output=True, text=True, timeout=3
                )
                if r.returncode == 0 and r.stdout.strip():
                    raw = float(r.stdout.strip().split("\n")[0])
                    return (raw / 10.0) - 273.15
            except Exception:
                pass

        return -1.0

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "cpu": self.cpu,
                "mem": self.mem,
                "net": self.net,
                "gpu": self.gpu,
                "tmp": self.tmp,
            }


_metrics = _SysMetrics()


# ── Organic Fluid Sodium Presence Orb ──────────────────────────────────────
class HudCanvas(QWidget):
    def __init__(self, face_path: str, parent=None):
        super().__init__(parent)
        self.setMinimumSize(260, 260)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        self.muted          = False
        self.speaking       = False
        self.state          = "INITIALISING"
        self.assistant_name = get_assistant_name()

        self._phase      = 0.0
        self._scale      = 1.0
        self._tgt_scale  = 1.0
        self._energy     = 0.35
        self._tgt_energy = 0.35
        self._last_t     = time.time()
        self._orbits     = [0.0, 2.1, 4.2]
        self._ripples: list[float] = []
        self._wave_vals: list[float] = [4.0] * 24
        self._face_px: QPixmap | None = None
        self._load_face(face_path)

        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._tmr.start(16)

    def _load_face(self, path: str):
        try:
            from PIL import Image, ImageDraw
            import io
            img = Image.open(path).convert("RGBA")
            sz  = min(img.size)
            img = img.resize((sz, sz), Image.LANCZOS)
            mk  = Image.new("L", (sz, sz), 0)
            ImageDraw.Draw(mk).ellipse((2, 2, sz - 2, sz - 2), fill=255)
            img.putalpha(mk)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            px = QPixmap()
            px.loadFromData(buf.getvalue())
            self._face_px = px
        except Exception:
            self._face_px = None

    def _step(self):
        dt_speed = 0.075 if self.speaking else (0.015 if self.muted else 0.032)
        self._phase += dt_speed

        now = time.time()
        if now - self._last_t > (0.14 if self.speaking else 0.65):
            if self.speaking:
                self._tgt_scale  = random.uniform(1.04, 1.12)
                self._tgt_energy = random.uniform(0.75, 1.0)
            elif self.muted:
                self._tgt_scale  = 0.96
                self._tgt_energy = 0.12
            elif self.state in ("THINKING", "PROCESSING"):
                self._tgt_scale  = random.uniform(1.01, 1.05)
                self._tgt_energy = 0.65
            else:
                self._tgt_scale  = random.uniform(0.99, 1.02)
                self._tgt_energy = 0.35
            self._last_t = now

        lerp = 0.25 if self.speaking else 0.10
        self._scale  += (self._tgt_scale  - self._scale)  * lerp
        self._energy += (self._tgt_energy - self._energy) * lerp

        orbit_speeds = [0.022, -0.016, 0.028] if self.speaking else [0.010, -0.007, 0.013]
        for i, spd in enumerate(orbit_speeds):
            self._orbits[i] = (self._orbits[i] + spd) % (2 * math.pi)

        # Soft ripples on speech
        self._ripples = [r + (0.022 if self.speaking else 0.010) for r in self._ripples if r < 1.0]
        if self.speaking and len(self._ripples) < 3 and random.random() < 0.055:
            self._ripples.append(0.0)
        elif not self.muted and not self.speaking and len(self._ripples) < 1 and random.random() < 0.008:
            self._ripples.append(0.0)

        # Smooth equalizer bars
        n = len(self._wave_vals)
        for i in range(n):
            cw = 1.0 - abs(i - (n - 1) / 2.0) / (n / 2.0)
            if self.muted:
                target = 3.0
            elif self.speaking:
                target = 4.0 + random.uniform(4.0, 22.0) * (0.3 + 0.7 * cw)
            elif self.state in ("THINKING", "PROCESSING"):
                wave = 0.5 + 0.5 * math.sin(self._phase * 2.5 + i * 0.55)
                target = 4.0 + wave * 12.0 * (0.35 + 0.65 * cw)
            else:
                wave = 0.5 + 0.5 * math.sin(self._phase * 1.4 + i * 0.45)
                target = 3.5 + wave * 6.0 * (0.4 + 0.6 * cw)
            self._wave_vals[i] += (target - self._wave_vals[i]) * (0.35 if self.speaking else 0.15)

        self.update()

    def _build_blob_path(self, cx: float, cy: float, radius: float, amp: float, phase_off: float) -> QPainterPath:
        pts: list[QPointF] = []
        steps = 64
        for i in range(steps):
            ang = (2.0 * math.pi * i) / steps
            deform = (
                math.sin(ang * 3.0 + self._phase + phase_off) * amp
                + math.cos(ang * 5.0 - self._phase * 1.3 + phase_off) * (amp * 0.55)
            )
            r = radius + deform
            pts.append(QPointF(cx + math.cos(ang) * r, cy + math.sin(ang) * r))
        path = QPainterPath()
        if pts:
            path.moveTo(pts[0])
            for pt in pts[1:]:
                path.lineTo(pt)
            path.closeSubpath()
        return path

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        W, H = self.width(), self.height()
        cx = W / 2.0
        cy = H / 2.0 - 20.0
        fw = min(W, H - 56)
        is_light = (C.NAME == "light")

        # Transparent card fill (parent card draws surface)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)

        if self.muted:
            primary_hex = C.MUTED_C
            secondary_hex = C.RED
        elif self.state in ("THINKING", "PROCESSING"):
            primary_hex = C.ACC2
            secondary_hex = C.PRI
        else:
            primary_hex = C.PRI
            secondary_hex = C.ACC

        # Soft ambient aura glow
        aura_r = fw * 0.46
        aura = QRadialGradient(cx, cy, aura_r)
        peak_a = int((55 if is_light else 95) * (0.55 + 0.45 * self._energy))
        aura.setColorAt(0.0, qcol(primary_hex, peak_a))
        aura.setColorAt(0.55, qcol(secondary_hex, peak_a // 3))
        aura.setColorAt(1.0, qcol(primary_hex, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(aura))
        p.drawEllipse(QRectF(cx - aura_r, cy - aura_r, aura_r * 2, aura_r * 2))

        # Expanding soft ripple waves
        for rp in self._ripples:
            rr = fw * (0.24 + rp * 0.24)
            alpha = int((1.0 - rp) * (110 if is_light else 145))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qcol(primary_hex, alpha), 1.6))
            p.drawEllipse(QRectF(cx - rr, cy - rr, rr * 2, rr * 2))

        # Minimalist atomic orbital ellipses + glowing electron dots (Sodium Na · 11 motif!)
        orbit_rx = fw * 0.38
        orbit_ry = fw * 0.16
        for idx, tilt in enumerate((-28.0, 28.0, 88.0)):
            p.save()
            p.translate(cx, cy)
            p.rotate(tilt)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(qcol(primary_hex, 42 if is_light else 52), 1.1))
            p.drawEllipse(QRectF(-orbit_rx, -orbit_ry, orbit_rx * 2, orbit_ry * 2))

            ang = self._orbits[idx]
            ex = math.cos(ang) * orbit_rx
            ey = math.sin(ang) * orbit_ry
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(qcol(primary_hex, 75)))
            p.drawEllipse(QPointF(ex, ey), 6.0, 6.0)
            p.setBrush(QBrush(qcol(primary_hex, 235)))
            p.drawEllipse(QPointF(ex, ey), 2.8, 2.8)
            p.restore()

        # Organic fluid morphing plasma layers
        base_r = fw * 0.245 * self._scale
        amp = fw * (0.018 if self.speaking else 0.008)

        if self._face_px:
            fsz = int(base_r * 2.0)
            scaled = self._face_px.scaled(
                fsz, fsz,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            p.drawPixmap(int(cx - fsz / 2), int(cy - fsz / 2), scaled)
        else:
            # Outer soft fluid wave
            blob_outer = self._build_blob_path(cx, cy, base_r * 1.08, amp * 1.4, 0.0)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(qcol(secondary_hex, 48 if is_light else 56)))
            p.drawPath(blob_outer)

            # Mid fluid wave
            blob_mid = self._build_blob_path(cx, cy, base_r * 1.02, amp, 2.1)
            p.setBrush(QBrush(qcol(primary_hex, 72 if is_light else 88)))
            p.drawPath(blob_mid)

            # Main luminous Sodium sphere
            core_grad = QRadialGradient(cx - base_r * 0.28, cy - base_r * 0.28, base_r * 1.35)
            if self.muted:
                core_grad.setColorAt(0.0, qcol("#fda4af", 240))
                core_grad.setColorAt(0.55, qcol(C.RED, 230))
                core_grad.setColorAt(1.0, qcol("#4c0519", 245))
            elif self.state in ("THINKING", "PROCESSING"):
                core_grad.setColorAt(0.0, qcol("#ede9fe", 250))
                core_grad.setColorAt(0.5, qcol(C.ACC2, 235))
                core_grad.setColorAt(1.0, qcol("#3b0764", 245))
            else:
                core_grad.setColorAt(0.0, qcol(C.ORB_CORE, 255))
                core_grad.setColorAt(0.48, qcol(C.ORB_MID, 245))
                core_grad.setColorAt(1.0, qcol(C.ORB_EDGE, 250))

            p.setBrush(QBrush(core_grad))
            p.setPen(QPen(qcol("#ffffff", 90 if is_light else 65), 1.5))
            p.drawEllipse(QRectF(cx - base_r, cy - base_r, base_r * 2, base_r * 2))

            # Crisp centered brand mark inside sphere (no Na / 11 subtitle)
            label = _format_orb_label(self.assistant_name)
            t_sz = max(11, int(base_r * 0.20))
            f_orb = _ui_font(t_sz, bold=True)
            f_orb.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 112)
            p.setFont(f_orb)
            p.setPen(QPen(qcol("#ffffff"), 1))
            p.drawText(
                QRectF(cx - base_r * 0.9, cy - base_r * 0.22, base_r * 1.8, base_r * 0.44),
                Qt.AlignmentFlag.AlignCenter,
                label,
            )

        # Minimalist audio waveform at bottom of orb stage
        wy = cy + fw * 0.44
        n_bars = len(self._wave_vals)
        bw = 5
        gap = 4
        total_w = n_bars * (bw + gap) - gap
        wx0 = (W - total_w) / 2.0
        for i, val in enumerate(self._wave_vals):
            hgt = max(3.0, val)
            alpha = 150 if self.muted else (235 if self.speaking else 160)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(qcol(primary_hex, alpha)))
            p.drawRoundedRect(
                QRectF(wx0 + i * (bw + gap), wy - hgt / 2.0, bw, hgt),
                2.5, 2.5,
            )


# ── Circular Arc Gauge for Telemetry Dashboard ─────────────────────────────
class RadialGaugeCard(QWidget):
    def __init__(self, title: str, color_key: str = "PRI", parent=None):
        super().__init__(parent)
        self._title     = title
        self._color_key = color_key
        self._value     = 0.0
        self._text      = "--"
        self._sub       = ""
        self.setMinimumSize(148, 152)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_value(self, pct: float, text: str, sub: str = ""):
        self._value = max(0.0, min(100.0, pct))
        self._text  = text
        self._sub   = sub
        self.update()

    def _resolve_color(self) -> str:
        if self._value > 85:
            return C.RED
        if self._value > 68:
            return C.ACC
        return getattr(C, self._color_key, C.PRI)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()

        # Card background
        p.setBrush(QBrush(qcol(C.SURFACE)))
        p.setPen(QPen(qcol(C.BORDER), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 14, 14)

        # Title
        p.setFont(_ui_font(9, bold=True))
        p.setPen(QPen(qcol(C.TEXT_MED), 1))
        p.drawText(QRectF(14, 10, W - 28, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._title)

        # Arc geometry
        cx = W / 2.0
        cy = H / 2.0 + 14.0
        r  = min(W * 0.34, (H - 46) * 0.42)
        arc_rect = QRectF(cx - r, cy - r, r * 2, r * 2)

        # Track arc (240 deg sweep)
        track_pen = QPen(qcol(C.BAR_BG), 8)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        p.setPen(track_pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(arc_rect, 210 * 16, -240 * 16)

        # Value arc
        col = self._resolve_color()
        sweep = -int(240.0 * (self._value / 100.0) * 16)
        if sweep != 0:
            val_pen = QPen(qcol(col), 8)
            val_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            p.setPen(val_pen)
            p.drawArc(arc_rect, 210 * 16, sweep)

        # Value text
        p.setFont(_mono_font(13, bold=True))
        p.setPen(QPen(qcol(C.TEXT if self._text != "--" else C.TEXT_DIM), 1))
        p.drawText(QRectF(0, cy - 16, W, 24), Qt.AlignmentFlag.AlignCenter, self._text)

        if self._sub:
            p.setFont(_ui_font(7))
            p.setPen(QPen(qcol(C.TEXT_DIM), 1))
            p.drawText(QRectF(0, cy + 12, W, 16), Qt.AlignmentFlag.AlignCenter, self._sub)


# Backwards-compatible linear MetricBar if anything imports it
class MetricBar(QWidget):
    def __init__(self, label: str, color_key: str = "PRI", parent=None):
        super().__init__(parent)
        self._label     = label
        self._color_key = color_key
        self._value     = 0.0
        self._text      = "--"
        self.setFixedHeight(44)
        self.setMinimumWidth(90)

    def set_value(self, pct: float, text: str):
        self._value = max(0.0, min(100.0, pct))
        self._text  = text
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.setBrush(QBrush(qcol(C.PANEL2)))
        p.setPen(QPen(qcol(C.BORDER), 1))
        p.drawRoundedRect(QRectF(0.5, 0.5, W - 1, H - 1), 8, 8)
        bar_h, bar_x, bar_y, bar_w = 5, 10, H - 13, W - 20
        p.setBrush(QBrush(qcol(C.BAR_BG)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(bar_x, bar_y, bar_w, bar_h), 2.5, 2.5)
        col = C.RED if self._value > 85 else (C.ACC if self._value > 65 else getattr(C, self._color_key, C.PRI))
        fw = max(0.0, bar_w * self._value / 100.0)
        if fw > 1.5:
            p.setBrush(QBrush(qcol(col)))
            p.drawRoundedRect(QRectF(bar_x, bar_y, fw, bar_h), 2.5, 2.5)
        p.setFont(_ui_font(8, bold=True))
        p.setPen(QPen(qcol(C.TEXT_MED), 1))
        p.drawText(QRectF(10, 5, 56, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self._label)
        p.setFont(_mono_font(9, bold=True))
        p.setPen(QPen(qcol(col if self._text != "--" else C.TEXT_DIM), 1))
        p.drawText(QRectF(0, 5, W - 10, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, self._text)


# ── Modern Conversation & Activity Stream ──────────────────────────────────
class LogWidget(QTextEdit):
    _sig = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setFont(_ui_font(10))
        self._queue: list[str] = []
        self._entries: list[tuple[str, str]] = []
        self._typing  = False
        self._text    = ""
        self._pos     = 0
        self._tag     = "sys"
        self.assistant_name = get_assistant_name()
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._step)
        self._sig.connect(self._enqueue)
        self.apply_theme()

    def _tag_color(self, tag: str) -> QColor:
        return {
            "you":  qcol(C.TEXT),
            "ai":   qcol(C.PRI),
            "err":  qcol(C.RED),
            "file": qcol(C.GREEN),
            "sys":  qcol(C.TEXT_MED),
        }.get(tag, qcol(C.TEXT_MED))

    def apply_theme(self):
        self.setStyleSheet(f"""
            QTextEdit {{
                background: {C.SURFACE};
                color: {C.TEXT};
                border: none;
                padding: 12px 14px;
                selection-background-color: {C.PRI_GHO};
            }}
            QScrollBar:vertical {{
                background: transparent;
                width: 7px;
                margin: 6px 2px 6px 0px;
                border: none;
            }}
            QScrollBar::handle:vertical {{
                background: {C.BORDER_B};
                border-radius: 3px;
                min-height: 28px;
            }}
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
                height: 0px;
            }}
        """)
        self._rerender_entries()

    def _rerender_entries(self):
        self.clear()
        cur = self.textCursor()
        for tag, line in self._entries:
            fmt = cur.charFormat()
            fmt.setForeground(QBrush(self._tag_color(tag)))
            fmt.setFontWeight(QFont.Weight.DemiBold if tag in ("you", "ai") else QFont.Weight.Normal)
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText(line + "\n\n", fmt)
        if self._typing and self._pos > 0:
            fmt = cur.charFormat()
            fmt.setForeground(QBrush(self._tag_color(self._tag)))
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText(self._text[:self._pos], fmt)
        self.setTextCursor(cur)
        self.ensureCursorVisible()

    def append_log(self, text: str):
        self._sig.emit(text)

    def _enqueue(self, text: str):
        self._queue.append(text)
        if not self._typing:
            self._next()

    def _next(self):
        if not self._queue:
            self._typing = False
            return
        self._typing = True
        self._text   = self._queue.pop(0)
        self._pos    = 0
        tl = self._text.lower()
        curr_name = getattr(self, "assistant_name", "SODIUM").lower()
        if tl.startswith("you:"):
            self._tag = "you"
        elif (tl.startswith("sodium:") or tl.startswith("jarvis:")
              or tl.startswith(f"{curr_name}:") or tl.startswith("ai:")):
            self._tag = "ai"
        elif tl.startswith("file:"):
            self._tag = "file"
        elif "err" in tl:
            self._tag = "err"
        else:
            self._tag = "sys"
        self._tmr.start(4)

    def _step(self):
        if self._pos < len(self._text):
            ch  = self._text[self._pos]
            cur = self.textCursor()
            fmt = cur.charFormat()
            fmt.setForeground(QBrush(self._tag_color(self._tag)))
            fmt.setFontWeight(QFont.Weight.DemiBold if self._tag in ("you", "ai") else QFont.Weight.Normal)
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText(ch, fmt)
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            self._pos += 1
        else:
            self._tmr.stop()
            self._entries.append((self._tag, self._text))
            if len(self._entries) > 400:
                self._entries = self._entries[-300:]
            cur = self.textCursor()
            cur.movePosition(cur.MoveOperation.End)
            cur.insertText("\n\n")
            self.setTextCursor(cur)
            self.ensureCursorVisible()
            QTimer.singleShot(14, self._next)


_FILE_ICONS = {
    "image":   ("🖼", "#38bdf8"), "video":   ("🎬", "#fb923c"),
    "audio":   ("🎵", "#a78bfa"), "pdf":     ("📄", "#f43f5e"),
    "word":    ("📝", "#60a5fa"), "excel":   ("📊", "#10b981"),
    "code":    ("💻", "#f59e0b"), "archive": ("📦", "#fb923c"),
    "pptx":    ("📊", "#f97316"), "text":    ("📃", "#94a3b8"),
    "data":    ("🔧", "#38bdf8"), "unknown": ("📎", "#94a3b8"),
}
_EXT_TO_CAT = {
    **dict.fromkeys(["jpg", "jpeg", "png", "gif", "webp", "bmp", "tiff", "svg", "ico"], "image"),
    **dict.fromkeys(["mp4", "avi", "mov", "mkv", "wmv", "flv", "webm", "m4v"],           "video"),
    **dict.fromkeys(["mp3", "wav", "ogg", "m4a", "aac", "flac", "wma", "opus"],          "audio"),
    **dict.fromkeys(["pdf"],                                                              "pdf"),
    **dict.fromkeys(["doc", "docx"],                                                      "word"),
    **dict.fromkeys(["xls", "xlsx", "ods"],                                               "excel"),
    **dict.fromkeys(["ppt", "pptx"],                                                      "pptx"),
    **dict.fromkeys(["py", "js", "ts", "jsx", "tsx", "html", "css", "java", "c", "cpp",
                     "cs", "go", "rs", "rb", "php", "swift", "kt", "sh", "sql", "lua"],  "code"),
    **dict.fromkeys(["zip", "rar", "tar", "gz", "7z", "bz2", "xz"],                      "archive"),
    **dict.fromkeys(["txt", "md", "rst", "log"],                                          "text"),
    **dict.fromkeys(["csv", "tsv", "json", "xml"],                                        "data"),
}


def _file_category(path: Path) -> str:
    return _EXT_TO_CAT.get(path.suffix.lower().lstrip("."), "unknown")


def _fmt_size(size: int) -> str:
    if   size < 1024:    return f"{size} B"
    elif size < 1024**2: return f"{size / 1024:.1f} KB"
    elif size < 1024**3: return f"{size / 1024**2:.1f} MB"
    else:                return f"{size / 1024**3:.1f} GB"


class FileDropZone(QWidget):
    file_selected = pyqtSignal(str)
    file_cleared  = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(78)
        self._current_file: str | None = None
        self._hovering    = False
        self._drag_over   = False
        self._dash_offset = 0.0
        self._anim_tmr = QTimer(self)
        self._anim_tmr.timeout.connect(self._animate)
        self._anim_tmr.start(45)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        self._canvas = _DropCanvas(self)
        layout.addWidget(self._canvas)

    def _animate(self):
        self._dash_offset = (self._dash_offset + 0.5) % 20
        self._canvas.update()

    def dragEnterEvent(self, e: QDragEnterEvent):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()
            self._drag_over = True
            self._canvas.update()

    def dragLeaveEvent(self, e):
        self._drag_over = False
        self._canvas.update()

    def dropEvent(self, e: QDropEvent):
        self._drag_over = False
        urls = e.mimeData().urls()
        if urls:
            path = urls[0].toLocalFile()
            if Path(path).is_file():
                self._set_file(path)
        self._canvas.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._browse()

    def enterEvent(self, e):
        self._hovering = True
        self._canvas.update()

    def leaveEvent(self, e):
        self._hovering = False
        self._canvas.update()

    def current_file(self) -> str | None:
        return self._current_file

    def clear_file(self):
        self._current_file = None
        self._canvas.update()
        self.file_cleared.emit()

    def _browse(self):
        path, _ = QFileDialog.getOpenFileName(
            self, f"Select a file for {get_assistant_name()}", str(Path.home()),
            "All Files (*.*);;"
            "Images (*.jpg *.jpeg *.png *.gif *.webp *.bmp *.svg);;"
            "Documents (*.pdf *.docx *.txt *.md *.pptx);;"
            "Data (*.csv *.xlsx *.json *.xml);;"
            "Code (*.py *.js *.ts *.html *.css *.java *.cpp *.go);;"
            "Audio (*.mp3 *.wav *.ogg *.m4a *.aac *.flac);;"
            "Video (*.mp4 *.avi *.mov *.mkv *.wmv *.webm);;"
            "Archives (*.zip *.rar *.tar *.gz *.7z)",
        )
        if path:
            self._set_file(path)

    def _set_file(self, path: str):
        self._current_file = path
        self._canvas.update()
        self.file_selected.emit(path)


class _DropCanvas(QWidget):
    def __init__(self, zone: FileDropZone):
        super().__init__(zone)
        self._z = zone

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        z    = self._z
        W, H = self.width(), self.height()
        rect = QRectF(1.5, 1.5, W - 3, H - 3)

        bg_hex = C.PRI_GHO if z._drag_over else (C.CARD_HOVER if z._hovering else C.PANEL2)
        p.setBrush(QBrush(qcol(bg_hex)))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(rect, 12, 12)

        if z._current_file:   border_col = qcol(C.GREEN, 210)
        elif z._drag_over:    border_col = qcol(C.PRI, 240)
        elif z._hovering:     border_col = qcol(C.PRI, 180)
        else:                 border_col = qcol(C.BORDER_B, 165)

        pen = QPen(border_col, 1.3, Qt.PenStyle.DashLine)
        pen.setDashOffset(z._dash_offset)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, 12, 12)

        if z._current_file:   self._paint_file(p, W, H)
        elif z._drag_over:    self._paint_drag_over(p, W, H)
        else:                 self._paint_idle(p, W, H, z._hovering)

    def _paint_idle(self, p, W, H, hover):
        # Compact horizontal drop prompt
        ic_rect = QRectF(14, (H - 38) / 2, 38, 38)
        p.setBrush(QBrush(qcol(C.PRI_GHO if hover else C.SURFACE)))
        p.setPen(QPen(qcol(C.PRI if hover else C.BORDER_B), 1))
        p.drawRoundedRect(ic_rect, 10, 10)

        cx, cy = ic_rect.center().x(), ic_rect.center().y()
        p.setPen(QPen(qcol(C.PRI if hover else C.TEXT_MED), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawLine(QPointF(cx, cy - 8), QPointF(cx, cy + 6))
        p.drawLine(QPointF(cx - 5, cy - 3), QPointF(cx, cy - 8))
        p.drawLine(QPointF(cx + 5, cy - 3), QPointF(cx, cy - 8))

        tx = 62
        tw = W - tx - 14
        p.setFont(_ui_font(9, bold=True))
        p.setPen(QPen(qcol(C.TEXT if hover else C.TEXT_MED), 1))
        p.drawText(QRectF(tx, H / 2 - 17, tw, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "Drop a file or click to attach")
        p.setFont(_ui_font(7))
        p.setPen(QPen(qcol(C.TEXT_DIM), 1))
        p.drawText(QRectF(tx, H / 2 + 2, tw, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   "PDF · Images · Docs · Code · Audio · Video")

    def _paint_drag_over(self, p, W, H):
        p.setFont(_ui_font(10, bold=True))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawText(QRectF(0, 0, W, H), Qt.AlignmentFlag.AlignCenter, "⬇  Release to attach file")

    def _paint_file(self, p, W, H):
        path = Path(self._z._current_file)
        cat  = _file_category(path)
        icon, icon_col = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        try:
            size_str = _fmt_size(path.stat().st_size)
        except Exception:
            size_str = "--"
        ext_str = path.suffix.upper().lstrip(".") or "FILE"

        badge_rect = QRectF(12, (H - 42) / 2, 42, 42)
        p.setBrush(QBrush(qcol(icon_col, 28)))
        p.setPen(QPen(qcol(icon_col, 95), 1))
        p.drawRoundedRect(badge_rect, 10, 10)
        p.setFont(QFont("Segoe UI Emoji", 16) if _OS == "Windows" else QFont("Arial", 16))
        p.setPen(QPen(qcol(icon_col), 1))
        p.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, icon)

        tx = 64
        tw = W - tx - 38
        p.setFont(_ui_font(9, bold=True))
        p.setPen(QPen(qcol(C.TEXT), 1))
        name = path.name if len(path.name) <= 28 else path.name[:25] + "…"
        p.drawText(QRectF(tx, H / 2 - 18, tw, 18), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)

        p.setFont(_mono_font(8, bold=True))
        p.setPen(QPen(qcol(C.PRI), 1))
        p.drawText(QRectF(tx, H / 2 + 2, tw, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   f"{ext_str}  ·  {size_str}")

        p.setFont(_ui_font(10, bold=True))
        p.setPen(QPen(qcol(C.RED, 210), 1))
        p.drawText(QRectF(W - 34, 0, 28, H), Qt.AlignmentFlag.AlignCenter, "✕")

    def mousePressEvent(self, e):
        z = self._z
        if z._current_file and e.pos().x() > self.width() - 34:
            z.clear_file()
        else:
            z.mousePressEvent(e)


class SetupOverlay(QWidget):
    done = pyqtSignal(str, str, str, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        detected = {"darwin": "mac", "windows": "windows"}.get(_OS.lower(), "linux")
        self._sel_os = detected

        layout = QVBoxLayout(self)
        layout.setContentsMargins(32, 26, 32, 26)
        layout.setSpacing(8)

        self._hdr_lbl = QLabel("SODIUM AI · SETUP")
        self._hdr_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hdr_lbl.setFont(_ui_font(13, bold=True))
        layout.addWidget(self._hdr_lbl)

        self._sub_lbl = QLabel("Connect your API keys to initialise SODIUM AI.")
        self._sub_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._sub_lbl.setFont(_ui_font(9))
        layout.addWidget(self._sub_lbl)
        layout.addSpacing(4)

        self._sep1 = QFrame()
        self._sep1.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(self._sep1)
        layout.addSpacing(4)

        self._field_labels: list[QLabel] = []

        def _field_lbl(txt: str) -> QLabel:
            w = QLabel(txt)
            w.setFont(_ui_font(8, bold=True))
            self._field_labels.append(w)
            return w

        layout.addWidget(_field_lbl("ASSISTANT NAME"))
        self._name_input = QLineEdit()
        self._name_input.setText(get_assistant_name())
        self._name_input.setPlaceholderText("SODIUM")
        self._name_input.setFont(_ui_font(10))
        self._name_input.setFixedHeight(38)
        layout.addWidget(self._name_input)
        layout.addSpacing(4)

        layout.addWidget(_field_lbl("GEMINI API KEY"))
        self._key_input = QLineEdit()
        self._key_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._key_input.setPlaceholderText("AIza…")
        self._key_input.setFont(_mono_font(9))
        self._key_input.setFixedHeight(38)
        layout.addWidget(self._key_input)
        layout.addSpacing(4)

        layout.addWidget(_field_lbl("OPENROUTER API KEY"))
        self._or_input = QLineEdit()
        self._or_input.setEchoMode(QLineEdit.EchoMode.Password)
        self._or_input.setPlaceholderText("sk-or-…")
        self._or_input.setFont(_mono_font(9))
        self._or_input.setFixedHeight(38)
        layout.addWidget(self._or_input)
        layout.addSpacing(6)

        self._sep2 = QFrame()
        self._sep2.setFrameShape(QFrame.Shape.HLine)
        layout.addWidget(self._sep2)
        layout.addSpacing(4)

        layout.addWidget(_field_lbl("OPERATING SYSTEM"))
        det_name = {"windows": "Windows", "mac": "macOS", "linux": "Linux"}[detected]
        self._det_lbl = QLabel(f"Auto-detected: {det_name}")
        self._det_lbl.setFont(_ui_font(8))
        layout.addWidget(self._det_lbl)

        os_row = QHBoxLayout()
        os_row.setSpacing(8)
        self._os_btns: dict[str, QPushButton] = {}
        for key, label in [("windows", "⊞  Windows"), ("mac", "⌘  macOS"), ("linux", "🐧  Linux")]:
            btn = QPushButton(label)
            btn.setFont(_ui_font(9, bold=True))
            btn.setFixedHeight(36)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _, k=key: self._sel(k))
            os_row.addWidget(btn)
            self._os_btns[key] = btn
        layout.addLayout(os_row)
        layout.addSpacing(10)

        self._init_btn = QPushButton("Launch SODIUM AI  →")
        self._init_btn.setFont(_ui_font(10, bold=True))
        self._init_btn.setFixedHeight(42)
        self._init_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._init_btn.clicked.connect(self._submit)
        layout.addWidget(self._init_btn)

        self.apply_theme()

    def apply_theme(self):
        self.setStyleSheet(f"""
            SetupOverlay {{
                background: {C.OVERLAY_BG};
                border: 1px solid {C.BORDER_B};
                border-radius: 18px;
            }}
        """)
        self._hdr_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        self._sub_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._det_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent;")
        for sep in (self._sep1, self._sep2):
            sep.setStyleSheet(f"color: {C.BORDER}; background: {C.BORDER}; max-height: 1px;")
        for lbl in self._field_labels:
            lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")

        inp_qss = f"""
            QLineEdit {{
                background: {C.INPUT_BG};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: 10px;
                padding: 4px 12px;
            }}
            QLineEdit:focus {{
                border: 1.5px solid {C.PRI};
            }}
        """
        for inp in (self._name_input, self._key_input, self._or_input):
            inp.setStyleSheet(inp_qss)

        self._init_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PRI};
                color: {C.ON_PRI};
                border: none;
                border-radius: 10px;
                font-weight: bold;
            }}
            QPushButton:hover {{
                background: {C.PRI_DIM};
            }}
        """)
        self._sel(self._sel_os)

    def _sel(self, key: str):
        self._sel_os = key
        for k, btn in self._os_btns.items():
            if k == key:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {C.PRI}; color: {C.ON_PRI};
                        border: none; border-radius: 10px; font-weight: bold;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {C.PANEL2}; color: {C.TEXT_MED};
                        border: 1px solid {C.BORDER}; border-radius: 10px;
                    }}
                    QPushButton:hover {{
                        color: {C.TEXT}; border: 1px solid {C.BORDER_B};
                        background: {C.CARD_HOVER};
                    }}
                """)

    def _submit(self):
        key = self._key_input.text().strip()
        or_key = self._or_input.text().strip()
        if not key:
            self._key_input.setStyleSheet(
                self._key_input.styleSheet() +
                f" QLineEdit {{ border: 1.5px solid {C.RED}; }}"
            )
            return
        if not or_key:
            self._or_input.setStyleSheet(
                self._or_input.styleSheet() +
                f" QLineEdit {{ border: 1.5px solid {C.RED}; }}"
            )
            return
        name = self._name_input.text().strip() or "SODIUM"
        self.done.emit(key, or_key, self._sel_os, name)


# ── Main SODIUM AI Window (Modern Rail + Top Bar + Split Workspace) ────────
class MainWindow(QMainWindow):
    _log_sig   = pyqtSignal(str)
    _state_sig = pyqtSignal(str)

    def __init__(self, face_path: str):
        super().__init__()
        self._theme_name = get_theme()
        C.apply(self._theme_name)

        self.assistant_name = get_assistant_name()
        self.setWindowTitle(f"{_format_assistant_title(self.assistant_name)} — Workspace")
        self.setMinimumSize(_MIN_W, _MIN_H)
        self.resize(_DEFAULT_W, _DEFAULT_H)

        screen = QApplication.primaryScreen().availableGeometry()
        self.move(
            (screen.width()  - _DEFAULT_W) // 2,
            (screen.height() - _DEFAULT_H) // 2,
        )

        self.on_text_command  = None
        self._muted           = False
        self._current_file: str | None = None
        self._hand_controller: HandControlController | None = None
        self._hand_control_active: bool = False
        self._current_nav: int = 0  # 0=Workspace, 1=Hand, 2=Telemetry

        self._central = QWidget()
        self.setCentralWidget(self._central)

        outer = QHBoxLayout(self._central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # 1. Left Navigation Rail
        self._rail = self._build_nav_rail()
        outer.addWidget(self._rail, stretch=0)

        # 2. Main Right Column (Top Bar + Stacked Pages)
        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(0)

        self._top_bar = self._build_top_bar()
        right_col.addWidget(self._top_bar, stretch=0)

        self._center_stack = QStackedWidget()
        self._center_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        # Page 0: Modern Split Assistant Workspace
        self._workspace_page = self._build_workspace_page(face_path)
        self._center_stack.addWidget(self._workspace_page)

        # Page 1: Hand Control Panel
        if _HAND_CONTROL_AVAILABLE:
            self._hand_panel = HandControlPanel(parent=self, on_stop=self.stop_hand_control)
            self._center_stack.addWidget(self._hand_panel)
        else:
            self._hand_panel = None
            placeholder = QLabel("Hand Control module is unavailable.")
            placeholder.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._center_stack.addWidget(placeholder)

        # Page 2: Full System Telemetry Dashboard
        self._telemetry_page = self._build_telemetry_page()
        self._center_stack.addWidget(self._telemetry_page)

        right_col.addWidget(self._center_stack, stretch=1)
        outer.addLayout(right_col, stretch=1)

        # Timers
        self._clock_tmr = QTimer(self)
        self._clock_tmr.timeout.connect(self._tick_clock)
        self._clock_tmr.start(1000)
        self._tick_clock()

        self._metric_tmr = QTimer(self)
        self._metric_tmr.timeout.connect(self._update_metrics)
        self._metric_tmr.start(2000)
        self._update_metrics()

        self._log_sig.connect(self._log.append_log)
        self._state_sig.connect(self._apply_state)

        self._overlay: SetupOverlay | None = None
        self._apply_theme(self._theme_name, persist=False)
        self._set_nav(0)

        self._ready = self._check_config()
        if not self._ready:
            self._show_setup()

        # Shortcuts
        QShortcut(QKeySequence("F4"), self).activated.connect(self._toggle_mute)
        QShortcut(QKeySequence("F11"), self).activated.connect(self._toggle_fullscreen)
        QShortcut(QKeySequence("Ctrl+T"), self).activated.connect(self._toggle_theme)

    # ── Navigation Rail ────────────────────────────────────────────────────
    def _build_nav_rail(self) -> QWidget:
        rail = QWidget()
        rail.setFixedWidth(_RAIL_W)
        lay = QVBoxLayout(rail)
        lay.setContentsMargins(10, 14, 10, 14)
        lay.setSpacing(10)

        # Sodium Monogram Logo
        self._logo_badge = QLabel("S")
        self._logo_badge.setFixedSize(44, 44)
        self._logo_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._logo_badge.setFont(_ui_font(16, bold=True))
        self._logo_badge.setToolTip("SODIUM AI")
        lay.addWidget(self._logo_badge, alignment=Qt.AlignmentFlag.AlignHCenter)

        lay.addSpacing(10)

        def _nav_btn(icon: str, tip: str, idx: int) -> QPushButton:
            b = QPushButton(icon)
            b.setFixedSize(44, 44)
            b.setFont(_ui_font(14, bold=True))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setToolTip(tip)
            b.clicked.connect(lambda: self._on_nav_click(idx))
            return b

        self._nav_home = _nav_btn("◎", "SODIUM Workspace", 0)
        self._nav_hand = _nav_btn("🖐", "Hand Control Vision", 1)
        self._nav_sys  = _nav_btn("📊", "System Telemetry", 2)
        self._nav_btns = [self._nav_home, self._nav_hand, self._nav_sys]

        for b in self._nav_btns:
            lay.addWidget(b, alignment=Qt.AlignmentFlag.AlignHCenter)

        lay.addStretch()

        # Bottom utility controls on rail
        self._rail_mic = QPushButton("🎙")
        self._rail_mic.setFixedSize(44, 40)
        self._rail_mic.setFont(_ui_font(13))
        self._rail_mic.setCursor(Qt.CursorShape.PointingHandCursor)
        self._rail_mic.setToolTip("Toggle Microphone [F4]")
        self._rail_mic.clicked.connect(self._toggle_mute)
        lay.addWidget(self._rail_mic, alignment=Qt.AlignmentFlag.AlignHCenter)

        self._rail_theme = QPushButton("☀")
        self._rail_theme.setFixedSize(44, 40)
        self._rail_theme.setFont(_ui_font(13))
        self._rail_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self._rail_theme.setToolTip("Switch Light / Dark Theme [Ctrl+T]")
        self._rail_theme.clicked.connect(self._toggle_theme)
        lay.addWidget(self._rail_theme, alignment=Qt.AlignmentFlag.AlignHCenter)

        self._rail_fs = QPushButton("⛶")
        self._rail_fs.setFixedSize(44, 40)
        self._rail_fs.setFont(_ui_font(13))
        self._rail_fs.setCursor(Qt.CursorShape.PointingHandCursor)
        self._rail_fs.setToolTip("Toggle Fullscreen [F11]")
        self._rail_fs.clicked.connect(self._toggle_fullscreen)
        lay.addWidget(self._rail_fs, alignment=Qt.AlignmentFlag.AlignHCenter)

        return rail

    def _on_nav_click(self, idx: int):
        if idx == 1:
            if not self._hand_control_active:
                self.start_hand_control()
            else:
                self._set_nav(1)
        else:
            if self._hand_control_active and idx == 0:
                self.stop_hand_control()
            else:
                self._set_nav(idx)

    def _set_nav(self, idx: int):
        self._current_nav = idx
        self._center_stack.setCurrentIndex(idx)
        self._style_nav_buttons()

    # ── Slim Top Bar ───────────────────────────────────────────────────────
    def _build_top_bar(self) -> QWidget:
        bar = QWidget()
        bar.setFixedHeight(56)
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(20, 0, 20, 0)
        lay.setSpacing(12)

        # Brand title + subtitle
        title_box = QHBoxLayout()
        title_box.setSpacing(10)
        self._title_lbl = QLabel(_format_assistant_title(self.assistant_name))
        f_t = _ui_font(13, bold=True)
        f_t.setLetterSpacing(QFont.SpacingType.PercentageSpacing, 108)
        self._title_lbl.setFont(f_t)
        title_box.addWidget(self._title_lbl)

        self._state_pill = QLabel("●  LISTENING")
        self._state_pill.setFixedHeight(26)
        self._state_pill.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._state_pill.setFont(_mono_font(8, bold=True))
        title_box.addWidget(self._state_pill)
        lay.addLayout(title_box)

        lay.addStretch()

        # Compact live telemetry pills (click to open full telemetry dashboard)
        self._chip_cpu = QPushButton("CPU  --")
        self._chip_mem = QPushButton("MEM  --")
        self._chip_net = QPushButton("NET  --")
        self._top_chips = [self._chip_cpu, self._chip_mem, self._chip_net]
        for ch in self._top_chips:
            ch.setFixedHeight(28)
            ch.setFont(_mono_font(8, bold=True))
            ch.setCursor(Qt.CursorShape.PointingHandCursor)
            ch.setToolTip("Open System Telemetry Dashboard")
            ch.clicked.connect(lambda: self._set_nav(2))
            lay.addWidget(ch)

        # Theme pill button in top bar too for instant discoverability
        self._theme_btn = QPushButton("☀ Light")
        self._theme_btn.setFixedHeight(28)
        self._theme_btn.setFont(_ui_font(8, bold=True))
        self._theme_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._theme_btn.setToolTip("Switch Light / Dark theme [Ctrl+T]")
        self._theme_btn.clicked.connect(self._toggle_theme)
        lay.addWidget(self._theme_btn)

        # Clock
        clock_col = QVBoxLayout()
        clock_col.setSpacing(0)
        clock_col.setContentsMargins(6, 10, 0, 10)
        self._clock_lbl = QLabel("00:00:00")
        self._clock_lbl.setFont(_mono_font(11, bold=True))
        self._clock_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        clock_col.addWidget(self._clock_lbl)

        self._date_lbl = QLabel("")
        self._date_lbl.setFont(_ui_font(7))
        self._date_lbl.setAlignment(Qt.AlignmentFlag.AlignRight)
        clock_col.addWidget(self._date_lbl)
        lay.addLayout(clock_col)

        return bar

    # ── Page 0: Modern Split Assistant Workspace ───────────────────────────
    def _build_workspace_page(self, face_path: str) -> QWidget:
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(16, 14, 16, 16)
        lay.setSpacing(14)

        # Left Stage: Sodium Core Presence Card
        self._orb_card = QWidget()
        self._orb_card.setMinimumWidth(320)
        self._orb_card.setMaximumWidth(420)
        orb_lay = QVBoxLayout(self._orb_card)
        orb_lay.setContentsMargins(16, 16, 16, 16)
        orb_lay.setSpacing(12)

        # Card top mini-header
        orb_top = QHBoxLayout()
        self._orb_hdr = QLabel("SODIUM CORE")
        self._orb_hdr.setFont(_mono_font(8, bold=True))
        orb_top.addWidget(self._orb_hdr)
        orb_top.addStretch()
        self._sub_lbl = QLabel(_get_assistant_subtitle(self.assistant_name))
        self._sub_lbl.setFont(_ui_font(8))
        orb_top.addWidget(self._sub_lbl)
        orb_lay.addLayout(orb_top)

        # Organic Fluid Orb
        self.hud = HudCanvas(face_path)
        self.hud.assistant_name = self.assistant_name
        orb_lay.addWidget(self.hud, stretch=1)

        # Quick Action Row (Hand Control + Microphone)
        qa_row = QHBoxLayout()
        qa_row.setSpacing(8)
        self._hand_btn = QPushButton("🖐  Hand Control")
        self._hand_btn.setFixedHeight(36)
        self._hand_btn.setFont(_ui_font(8, bold=True))
        self._hand_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hand_btn.clicked.connect(self._toggle_hand_control)
        qa_row.addWidget(self._hand_btn)

        self._mute_btn = QPushButton("🎙  Mic Active")
        self._mute_btn.setFixedHeight(36)
        self._mute_btn.setFont(_ui_font(8, bold=True))
        self._mute_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._mute_btn.clicked.connect(self._toggle_mute)
        qa_row.addWidget(self._mute_btn)
        orb_lay.addLayout(qa_row)

        # Compact Drag-and-Drop File Card
        self._drop_zone = FileDropZone()
        self._drop_zone.file_selected.connect(self._on_file_selected)
        self._drop_zone.file_cleared.connect(self._on_file_cleared)
        orb_lay.addWidget(self._drop_zone)

        lay.addWidget(self._orb_card, stretch=4)

        # Right Stage: Conversation Stream + Floating Command Dock
        self._chat_card = QWidget()
        chat_lay = QVBoxLayout(self._chat_card)
        chat_lay.setContentsMargins(0, 0, 0, 0)
        chat_lay.setSpacing(0)

        # Conversation Header
        self._chat_hdr_w = QWidget()
        self._chat_hdr_w.setFixedHeight(46)
        ch_lay = QHBoxLayout(self._chat_hdr_w)
        ch_lay.setContentsMargins(18, 0, 18, 0)

        self._chat_title = QLabel("CONVERSATION & ACTIVITY")
        self._chat_title.setFont(_mono_font(8, bold=True))
        ch_lay.addWidget(self._chat_title)
        ch_lay.addStretch()

        self._file_hint = QLabel("Ready for voice or text")
        self._file_hint.setFont(_ui_font(8))
        ch_lay.addWidget(self._file_hint)
        chat_lay.addWidget(self._chat_hdr_w)

        # Activity / Chat Log
        self._log = LogWidget()
        chat_lay.addWidget(self._log, stretch=1)

        # Floating Command Composer Container
        composer_wrap = QWidget()
        cw_lay = QVBoxLayout(composer_wrap)
        cw_lay.setContentsMargins(14, 10, 14, 14)
        cw_lay.setSpacing(6)

        self._composer_box = QWidget()
        self._composer_box.setFixedHeight(50)
        cb_lay = QHBoxLayout(self._composer_box)
        cb_lay.setContentsMargins(8, 6, 8, 6)
        cb_lay.setSpacing(8)

        self._attach_btn = QPushButton("📎")
        self._attach_btn.setFixedSize(36, 36)
        self._attach_btn.setFont(_ui_font(12))
        self._attach_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._attach_btn.setToolTip("Attach a file")
        self._attach_btn.clicked.connect(self._drop_zone._browse)
        cb_lay.addWidget(self._attach_btn)

        self._input = QLineEdit()
        self._input.setPlaceholderText("Ask SODIUM AI anything or type a command…")
        self._input.setFont(_ui_font(10))
        self._input.setFixedHeight(36)
        self._input.returnPressed.connect(self._send)
        cb_lay.addWidget(self._input, stretch=1)

        self._send_btn = QPushButton("↑")
        self._send_btn.setFixedSize(38, 36)
        self._send_btn.setFont(_ui_font(13, bold=True))
        self._send_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._send_btn.setToolTip("Send command")
        self._send_btn.clicked.connect(self._send)
        cb_lay.addWidget(self._send_btn)

        cw_lay.addWidget(self._composer_box)

        # Subtle shortcut hint row
        self._hint_bar = QLabel("F4 Mute   ·   F11 Fullscreen   ·   Ctrl+T Light/Dark Theme")
        self._hint_bar.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint_bar.setFont(_ui_font(7))
        cw_lay.addWidget(self._hint_bar)

        chat_lay.addWidget(composer_wrap)
        lay.addWidget(self._chat_card, stretch=6)

        return page

    # ── Page 2: Full System Telemetry Dashboard ────────────────────────────
    def _build_telemetry_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(20, 16, 20, 20)
        lay.setSpacing(14)

        hdr_row = QHBoxLayout()
        self._tel_title = QLabel("SYSTEM TELEMETRY")
        self._tel_title.setFont(_ui_font(13, bold=True))
        hdr_row.addWidget(self._tel_title)
        hdr_row.addStretch()

        self._tel_back_btn = QPushButton("←  Back to Workspace")
        self._tel_back_btn.setFixedHeight(32)
        self._tel_back_btn.setFont(_ui_font(8, bold=True))
        self._tel_back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._tel_back_btn.clicked.connect(lambda: self._set_nav(0))
        hdr_row.addWidget(self._tel_back_btn)
        lay.addLayout(hdr_row)

        # Gauge Grid
        grid = QGridLayout()
        grid.setSpacing(14)

        self._gauge_cpu = RadialGaugeCard("CPU USAGE", "PRI")
        self._gauge_mem = RadialGaugeCard("MEMORY", "ACC2")
        self._gauge_net = RadialGaugeCard("NETWORK", "GREEN")
        self._gauge_gpu = RadialGaugeCard("GPU LOAD", "ACC")
        self._gauge_tmp = RadialGaugeCard("TEMPERATURE", "TEMP")

        grid.addWidget(self._gauge_cpu, 0, 0)
        grid.addWidget(self._gauge_mem, 0, 1)
        grid.addWidget(self._gauge_net, 0, 2)
        grid.addWidget(self._gauge_gpu, 1, 0)
        grid.addWidget(self._gauge_tmp, 1, 1)

        # System Info Card in slot (1, 2)
        self._sys_info_card = QWidget()
        si_lay = QVBoxLayout(self._sys_info_card)
        si_lay.setContentsMargins(16, 14, 16, 14)
        si_lay.setSpacing(10)

        self._si_hdr = QLabel("HOST STATUS")
        self._si_hdr.setFont(_ui_font(9, bold=True))
        si_lay.addWidget(self._si_hdr)

        self._uptime_lbl = QLabel("UPTIME      --:--")
        self._uptime_lbl.setFont(_mono_font(9, bold=True))
        si_lay.addWidget(self._uptime_lbl)

        self._proc_lbl = QLabel("PROCESSES   --")
        self._proc_lbl.setFont(_mono_font(9))
        si_lay.addWidget(self._proc_lbl)

        os_name = {"Windows": "Windows", "Darwin": "macOS", "Linux": "Linux"}.get(_OS, _OS)
        self._os_lbl = QLabel(f"PLATFORM    {os_name}")
        self._os_lbl.setFont(_mono_font(9))
        si_lay.addWidget(self._os_lbl)

        self._core_lbl = QLabel("ENGINE      SODIUM AI CORE")
        self._core_lbl.setFont(_mono_font(9, bold=True))
        si_lay.addWidget(self._core_lbl)
        si_lay.addStretch()

        grid.addWidget(self._sys_info_card, 1, 2)
        lay.addLayout(grid, stretch=1)

        return page

    # ── Theme Engine ───────────────────────────────────────────────────────
    def _toggle_theme(self):
        next_theme = "light" if self._theme_name == "dark" else "dark"
        self._apply_theme(next_theme, persist=True)

    def _style_nav_buttons(self):
        for idx, btn in enumerate(self._nav_btns):
            active = (idx == self._current_nav)
            if active:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: {C.PRI_GHO};
                        color: {C.PRI};
                        border: 1.5px solid {C.PRI};
                        border-radius: 12px;
                    }}
                """)
            else:
                btn.setStyleSheet(f"""
                    QPushButton {{
                        background: transparent;
                        color: {C.TEXT_MED};
                        border: 1px solid transparent;
                        border-radius: 12px;
                    }}
                    QPushButton:hover {{
                        background: {C.CARD_HOVER};
                        color: {C.TEXT};
                    }}
                """)

    def _apply_theme(self, theme_name: str, persist: bool = False):
        self._theme_name = theme_name if theme_name in THEMES else "dark"
        pal = C.apply(self._theme_name)
        if persist:
            try:
                set_theme(self._theme_name)
            except Exception:
                pass

        self._central.setStyleSheet(f"background: {C.BG};")

        # Left Rail
        self._rail.setStyleSheet(f"background: {C.RAIL}; border-right: 1px solid {C.BORDER};")
        self._logo_badge.setStyleSheet(f"""
            QLabel {{
                background: {C.PRI};
                color: {C.ON_PRI};
                border-radius: 12px;
                font-weight: bold;
            }}
        """)
        self._style_nav_buttons()

        rail_util_qss = f"""
            QPushButton {{
                background: transparent;
                color: {C.TEXT_MED};
                border: 1px solid transparent;
                border-radius: 10px;
            }}
            QPushButton:hover {{
                background: {C.CARD_HOVER};
                color: {C.PRI};
            }}
        """
        self._rail_theme.setText("☀" if self._theme_name == "dark" else "☾")
        self._rail_theme.setStyleSheet(rail_util_qss)
        self._rail_fs.setStyleSheet(rail_util_qss)

        # Top Bar
        self._top_bar.setStyleSheet(f"background: {C.SURFACE}; border-bottom: 1px solid {C.BORDER};")
        self._title_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        self._clock_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        self._date_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; border: none;")

        chip_qss = f"""
            QPushButton {{
                background: {C.PANEL2};
                color: {C.TEXT_MED};
                border: 1px solid {C.BORDER};
                border-radius: 14px;
                padding: 0px 11px;
            }}
            QPushButton:hover {{
                color: {C.PRI};
                border: 1px solid {C.PRI};
                background: {C.PRI_GHO};
            }}
        """
        for ch in self._top_chips:
            ch.setStyleSheet(chip_qss)

        self._theme_btn.setText("☀  Light" if self._theme_name == "dark" else "☾  Dark")
        self._theme_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PRI_GHO};
                color: {C.PRI};
                border: 1px solid {C.PRI};
                border-radius: 14px;
                padding: 0px 12px;
            }}
            QPushButton:hover {{
                background: {C.PRI};
                color: {C.ON_PRI};
            }}
        """)

        # Workspace Cards
        card_qss = f"background: {C.SURFACE}; border: 1px solid {C.BORDER}; border-radius: 16px;"
        self._orb_card.setStyleSheet(card_qss)
        self._orb_hdr.setStyleSheet(f"color: {C.PRI}; background: transparent; border: none;")
        self._sub_lbl.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; border: none;")

        self._chat_card.setStyleSheet(card_qss)
        self._chat_hdr_w.setStyleSheet(
            f"background: transparent; border: none; border-bottom: 1px solid {C.BORDER}; border-radius: 0px;"
        )
        self._chat_title.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        self._file_hint.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; border: none;")

        self._log.apply_theme()
        self._drop_zone._canvas.update()

        self._composer_box.setStyleSheet(f"""
            QWidget {{
                background: {C.INPUT_BG};
                border: 1px solid {C.BORDER_B};
                border-radius: 14px;
            }}
        """)
        self._attach_btn.setStyleSheet(f"""
            QPushButton {{
                background: transparent;
                color: {C.TEXT_MED};
                border: none;
                border-radius: 9px;
            }}
            QPushButton:hover {{
                background: {C.CARD_HOVER};
                color: {C.PRI};
            }}
        """)
        self._input.setStyleSheet(f"""
            QLineEdit {{
                background: transparent;
                color: {C.TEXT};
                border: none;
                padding: 2px 4px;
            }}
        """)
        self._send_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.PRI};
                color: {C.ON_PRI};
                border: none;
                border-radius: 10px;
            }}
            QPushButton:hover {{
                background: {C.PRI_DIM};
            }}
        """)
        self._hint_bar.setStyleSheet(f"color: {C.TEXT_DIM}; background: transparent; border: none;")

        # Telemetry Page
        self._tel_title.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        self._tel_back_btn.setStyleSheet(f"""
            QPushButton {{
                background: {C.SURFACE};
                color: {C.TEXT};
                border: 1px solid {C.BORDER};
                border-radius: 10px;
                padding: 0px 14px;
            }}
            QPushButton:hover {{
                border: 1px solid {C.PRI};
                color: {C.PRI};
            }}
        """)
        self._sys_info_card.setStyleSheet(
            f"background: {C.SURFACE}; border: 1px solid {C.BORDER}; border-radius: 14px;"
        )
        self._si_hdr.setStyleSheet(f"color: {C.PRI}; background: transparent; border: none;")
        self._uptime_lbl.setStyleSheet(f"color: {C.GREEN}; background: transparent; border: none;")
        self._proc_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        self._os_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        self._core_lbl.setStyleSheet(f"color: {C.PRI}; background: transparent; border: none;")

        for g in (self._gauge_cpu, self._gauge_mem, self._gauge_net, self._gauge_gpu, self._gauge_tmp):
            g.update()

        self._style_mute_btn()
        self._style_hand_btn()
        self._update_state_pill()

        self.hud.update()
        if self._hand_panel is not None and hasattr(self._hand_panel, "apply_theme"):
            self._hand_panel.apply_theme(pal)
        if self._overlay is not None:
            self._overlay.apply_theme()

    def _update_state_pill(self):
        st = "MUTED" if self._muted else self.hud.state
        if st == "MUTED":
            txt, col, bg = "⊘  MUTED", C.MUTED_C, C.RED_BG
        elif st == "SPEAKING":
            txt, col, bg = "●  SPEAKING", C.PRI, C.PRI_GHO
        elif st in ("THINKING", "PROCESSING"):
            txt, col, bg = f"◈  {st}", C.ACC2, C.PANEL2
        elif st == "LISTENING":
            txt, col, bg = "●  LISTENING", C.GREEN, C.GREEN_BG
        else:
            txt, col, bg = f"●  {st}", C.PRI, C.PRI_GHO

        self._state_pill.setText(txt)
        self._state_pill.setStyleSheet(f"""
            QLabel {{
                color: {col};
                background: {bg};
                border: 1px solid {col};
                border-radius: 13px;
                padding: 0px 11px;
            }}
        """)

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._overlay and self._overlay.isVisible():
            ow, oh = 480, 480
            cw = self.centralWidget()
            self._overlay.setGeometry(
                (cw.width()  - ow) // 2,
                (cw.height() - oh) // 2,
                ow, oh,
            )

    def _tick_clock(self):
        self._clock_lbl.setText(time.strftime("%H:%M:%S"))
        self._date_lbl.setText(time.strftime("%a, %d %b"))

    def _update_metrics(self):
        snap = _metrics.snapshot()

        cpu = snap["cpu"]
        mem = snap["mem"]
        net = snap["net"]
        gpu = snap["gpu"]
        tmp = snap["tmp"]

        net_str = f"{net * 1024:.0f}KB/s" if net < 1.0 else f"{net:.1f}MB/s"
        net_pct = min(100.0, net * 10.0)

        self._chip_cpu.setText(f"CPU {cpu:.0f}%")
        self._chip_mem.setText(f"MEM {mem:.0f}%")
        self._chip_net.setText(f"NET {net_str}")

        self._gauge_cpu.set_value(cpu, f"{cpu:.0f}%", "Processor")
        self._gauge_mem.set_value(mem, f"{mem:.0f}%", "RAM")
        self._gauge_net.set_value(net_pct, net_str, "Throughput")

        if gpu >= 0:
            self._gauge_gpu.set_value(gpu, f"{gpu:.0f}%", "Graphics")
        else:
            self._gauge_gpu.set_value(0, "N/A", "No Sensor")

        if tmp >= 0:
            self._gauge_tmp.set_value(min(100.0, tmp), f"{tmp:.0f}°C", "Thermal")
        else:
            self._gauge_tmp.set_value(0, "N/A", "No Sensor")

        try:
            elapsed = time.time() - psutil.boot_time()
            h = int(elapsed // 3600)
            m = int((elapsed % 3600) // 60)
            self._uptime_lbl.setText(f"UPTIME      {h:02d}h {m:02d}m")
        except Exception:
            self._uptime_lbl.setText("UPTIME      --:--")

        try:
            self._proc_lbl.setText(f"PROCESSES   {len(psutil.pids())}")
        except Exception:
            self._proc_lbl.setText("PROCESSES   --")

    def _on_file_selected(self, path: str):
        self._current_file = path
        p    = Path(path)
        cat  = _file_category(p)
        icon, _ = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        size = _fmt_size(p.stat().st_size)
        self._file_hint.setText(f"{icon}  {p.name} ({size})")
        self._log.append_log(f"FILE: {p.name} ({size}) loaded")
        if self.on_text_command:
            msg = (
                f"[FILE_UPLOADED] path={path} | name={p.name} | "
                f"type={p.suffix.lstrip('.')} | size={size} | "
                f"Briefly tell the user you can see the file '{p.name}' "
                f"({size}) has been uploaded and ask what they'd like to do with it."
            )
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def _on_file_cleared(self):
        self._current_file = None
        self._file_hint.setText("Ready for voice or text")

    def _toggle_mute(self):
        self._muted = not self._muted
        self.hud.muted = self._muted
        self._style_mute_btn()
        if self._muted:
            self._apply_state("MUTED")
            self._log.append_log("SYS: Microphone muted.")
        else:
            self._apply_state("LISTENING")
            self._log.append_log("SYS: Microphone active.")

    def _style_mute_btn(self):
        if self._muted:
            self._mute_btn.setText("🔇  Muted")
            self._mute_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {C.RED_BG}; color: {C.MUTED_C};
                    border: 1px solid {C.MUTED_C}; border-radius: 10px;
                }}
                QPushButton:hover {{ background: {C.MUTED_C}; color: #ffffff; }}
            """)
            self._rail_mic.setText("🔇")
            self._rail_mic.setStyleSheet(f"""
                QPushButton {{
                    background: {C.RED_BG}; color: {C.MUTED_C};
                    border: 1px solid {C.MUTED_C}; border-radius: 10px;
                }}
            """)
        else:
            self._mute_btn.setText("🎙  Mic Active")
            self._mute_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {C.GREEN_BG}; color: {C.GREEN};
                    border: 1px solid {C.GREEN}; border-radius: 10px;
                }}
                QPushButton:hover {{ background: {C.GREEN}; color: {C.ON_PRI}; }}
            """)
            self._rail_mic.setText("🎙")
            self._rail_mic.setStyleSheet(f"""
                QPushButton {{
                    background: {C.GREEN_BG}; color: {C.GREEN};
                    border: 1px solid {C.GREEN}; border-radius: 10px;
                }}
            """)

    def _style_hand_btn(self):
        if not hasattr(self, "_hand_btn"):
            return
        if self._hand_control_active:
            self._hand_btn.setText("🛑  Stop Hand")
            self._hand_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {C.RED_BG}; color: {C.RED};
                    border: 1px solid {C.RED}; border-radius: 10px;
                }}
                QPushButton:hover {{ background: {C.RED}; color: #ffffff; }}
            """)
        else:
            self._hand_btn.setText("🖐  Hand Control")
            self._hand_btn.setStyleSheet(f"""
                QPushButton {{
                    background: {C.PRI_GHO}; color: {C.PRI};
                    border: 1px solid {C.PRI}; border-radius: 10px;
                }}
                QPushButton:hover {{ background: {C.PRI}; color: {C.ON_PRI}; }}
            """)

    def _toggle_hand_control(self):
        if self._hand_control_active:
            self.stop_hand_control()
        else:
            self.start_hand_control()

    def start_hand_control(self):
        if not _HAND_CONTROL_AVAILABLE or getattr(self, "_hand_panel", None) is None:
            self._log.append_log("ERR: Hand Control module is not available.")
            return

        if self._hand_control_active:
            self._set_nav(1)
            return

        self._hand_control_active = True
        self._style_hand_btn()
        self._set_nav(1)
        self._log.append_log("SYS: 🖐 Hand Control interface opened.")

        def _on_frame(frame):
            if self._hand_panel:
                self._hand_panel.bridge.frame_ready.emit(frame)

        def _on_status(status):
            if self._hand_panel:
                self._hand_panel.bridge.status_updated.emit(status)

        def _on_log(msg):
            self._log_sig.emit(msg)

        try:
            self._hand_controller = HandControlController(
                on_frame_ready=_on_frame,
                on_status_update=_on_status,
                on_log_message=_on_log,
            )
            ok = self._hand_controller.start()
            if not ok:
                self._log.append_log("ERR: Failed to start camera for Hand Control.")
                self.stop_hand_control()
        except Exception as e:
            self._log.append_log(f"ERR: Hand Control error: {e}")
            self.stop_hand_control()

    def stop_hand_control(self):
        if not self._hand_control_active and self._hand_controller is None:
            return

        self._hand_control_active = False
        self._style_hand_btn()
        self._set_nav(0)

        if self._hand_controller is not None:
            ctrl = self._hand_controller
            self._hand_controller = None
            threading.Thread(target=ctrl.stop, daemon=True, name="HandControlStopper").start()

        self._log.append_log(f"SYS: 🖐 Hand Control stopped. {_format_orb_label(self.assistant_name)} workspace active.")

    def closeEvent(self, event):
        if getattr(self, "_hand_controller", None) is not None:
            try:
                self._hand_controller.stop()
            except Exception:
                pass
        super().closeEvent(event)

    def _send(self):
        txt = self._input.text().strip()
        if not txt:
            return
        self._input.clear()
        self._log.append_log(f"You: {txt}")
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(txt,), daemon=True).start()

    def _apply_state(self, state: str):
        self.hud.state    = state
        self.hud.speaking = (state == "SPEAKING")
        self._update_state_pill()

    def _check_config(self) -> bool:
        if not API_FILE.exists():
            return False
        try:
            d = json.loads(API_FILE.read_text(encoding="utf-8"))
            return (bool(d.get("gemini_api_key")) and
                    bool(d.get("openrouter_api_key")) and
                    bool(d.get("os_system")))
        except Exception:
            return False

    def _show_setup(self):
        ov = SetupOverlay(self.centralWidget())
        cw = self.centralWidget()
        ow, oh = 480, 480
        ov.setGeometry(
            (cw.width()  - ow) // 2,
            (cw.height() - oh) // 2,
            ow, oh,
        )
        ov.done.connect(self._on_setup_done)
        ov.show()
        self._overlay = ov

    def set_assistant_name(self, name: str):
        self.assistant_name = name
        self.setWindowTitle(f"{_format_assistant_title(name)} — Workspace")
        if hasattr(self, "_title_lbl"):
            self._title_lbl.setText(_format_assistant_title(name))
        if hasattr(self, "_sub_lbl"):
            self._sub_lbl.setText(_get_assistant_subtitle(name))
        if hasattr(self, "hud"):
            self.hud.assistant_name = name
            self.hud.update()
        if hasattr(self, "_log"):
            self._log.assistant_name = name

    def _on_setup_done(self, key: str, or_key: str, os_name: str, name: str = "SODIUM"):
        self.set_assistant_name(name)
        os.makedirs(CONFIG_DIR, exist_ok=True)
        API_FILE.write_text(
            json.dumps({
                "assistant_name":     name,
                "gemini_api_key":     key,
                "openrouter_api_key": or_key,
                "os_system":          os_name,
                "theme":              self._theme_name,
            }, indent=4),
            encoding="utf-8",
        )
        self._ready = True
        if self._overlay:
            self._overlay.hide()
            self._overlay = None
        self._apply_state("LISTENING")
        self._log.append_log(f"SYS: Initialised. OS={os_name.upper()}. {name} online.")


class _RootShim:
    def __init__(self, app: QApplication):
        self._app = app

    def mainloop(self):
        self._app.exec()

    def protocol(self, *_):
        pass


class SodiumUI:
    def __init__(self, face_path: str, size=None):
        self._app = QApplication.instance() or QApplication(sys.argv)
        self._app.setStyle("Fusion")
        self._win = MainWindow(face_path)
        self._win.show()
        self.root = _RootShim(self._app)

    @property
    def muted(self) -> bool:
        return self._win._muted

    @muted.setter
    def muted(self, v: bool):
        if v != self._win._muted:
            self._win._toggle_mute()

    @property
    def current_file(self) -> str | None:
        return self._win._drop_zone.current_file()

    @property
    def on_text_command(self):
        return self._win.on_text_command

    @on_text_command.setter
    def on_text_command(self, cb):
        self._win.on_text_command = cb

    def set_state(self, state: str):
        self._win._state_sig.emit(state)

    def write_log(self, text: str):
        self._win._log_sig.emit(text)

    def wait_for_api_key(self):
        while not self._win._ready:
            time.sleep(0.1)

    def start_speaking(self):
        self.set_state("SPEAKING")

    def stop_speaking(self):
        if not self.muted:
            self.set_state("LISTENING")

    def set_assistant_name(self, name: str):
        self._win.set_assistant_name(name)

    def set_theme(self, theme: str):
        self._win._apply_theme(theme, persist=True)

    @property
    def theme(self) -> str:
        return self._win._theme_name

    def start_hand_control(self):
        self._win.start_hand_control()

    def stop_hand_control(self):
        self._win.stop_hand_control()

    @property
    def is_hand_control_active(self) -> bool:
        return self._win._hand_control_active


# Backwards-compatible alias
JarvisUI = SodiumUI

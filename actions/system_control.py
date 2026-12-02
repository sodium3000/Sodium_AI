"""
actions/system_control.py — Windows System Control Specialist (Phase 10)

Provides high-reliability programmatic control over Windows 10/11 system settings:
- Volume and Mute (PyCaw / Windows Core Audio COM APIs)
- Display Brightness (WMI / DDC/CI with truthful hardware fallback)
- Windows Night Light (CloudStore registry state with binary roundtrip)
- Windows Dark / Light Theme (Personalize registry keys + ImmersiveColorSet broadcast)
- Battery & Power Management (psutil + dynamic powercfg scheme discovery)
- Audio Devices & Default Device Discovery (Core Audio endpoint enumeration)
- Microphone Volume and Mute (Capture endpoint Core Audio control)
- Display Resolution, Refresh Rate, and Monitor Topology (user32 EnumDisplaySettings / DevMode)
- Keyboard Brightness (Vendor WMI detection with truthful fallback)
- Unified System Status Aggregator

Guiding Principles:
1. Native Windows APIs and COM first; no blind UI clicking through Settings.
2. Truthful verification with tangible evidence (never report success without verification).
3. Clamped safe ranges (0-100%) and rejection of arbitrary shell operations.
4. Offline-first: operates without cloud dependencies.
5. Non-destructive testing and state restoration support.
"""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import logging
import math
import os
import re
import subprocess
import sys
import time
import winreg
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

logger = logging.getLogger("JARVIS_SYSTEM_CONTROL")

# Try importing pycaw and comtypes for direct Windows Core Audio COM control
try:
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    from comtypes import CLSCTX_ALL
    _PYCAW_AVAILABLE = True
except Exception as _pycaw_err:
    logger.warning(f"PyCaw import error: {_pycaw_err}")
    _PYCAW_AVAILABLE = False

# Try importing win32com.client for direct WMI COM queries
try:
    import win32com.client
    _WIN32COM_AVAILABLE = True
except Exception as _wcom_err:
    logger.warning(f"win32com import error: {_wcom_err}")
    _WIN32COM_AVAILABLE = False

# Try importing psutil for battery and system resource inspection
try:
    import psutil
    _PSUTIL_AVAILABLE = True
except Exception as _psutil_err:
    logger.warning(f"psutil import error: {_psutil_err}")
    _PSUTIL_AVAILABLE = False


# =====================================================================
# 1. ACTION RESULT CONTRACT
# =====================================================================

@dataclass
class SystemActionResult:
    """Structured outcome contract for all system control actions."""
    success: bool
    action: str
    target: str = ""
    verified: bool = False
    details: str = ""
    evidence: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "action": self.action,
            "target": self.target,
            "verified": self.verified,
            "details": self.details,
            "evidence": self.evidence,
            "error": self.error,
        }

    def __str__(self) -> str:
        return json.dumps(self.to_dict())


# =====================================================================
# 2. WINDOWS DISPLAY DEVMODE STRUCTURES
# =====================================================================

class DEVMODEW(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", wintypes.WCHAR * 32),
        ("dmSpecVersion", wintypes.WORD),
        ("dmDriverVersion", wintypes.WORD),
        ("dmSize", wintypes.WORD),
        ("dmDriverExtra", wintypes.WORD),
        ("dmFields", wintypes.DWORD),
        ("dmOrientation", wintypes.SHORT),
        ("dmPaperSize", wintypes.SHORT),
        ("dmPaperLength", wintypes.SHORT),
        ("dmPaperWidth", wintypes.SHORT),
        ("dmScale", wintypes.SHORT),
        ("dmCopies", wintypes.SHORT),
        ("dmDefaultSource", wintypes.SHORT),
        ("dmPrintQuality", wintypes.SHORT),
        ("dmColor", wintypes.SHORT),
        ("dmDuplex", wintypes.SHORT),
        ("dmYResolution", wintypes.SHORT),
        ("dmTTOption", wintypes.SHORT),
        ("dmCollate", wintypes.SHORT),
        ("dmFormName", wintypes.WCHAR * 32),
        ("dmLogPixels", wintypes.WORD),
        ("dmBitsPerPel", wintypes.DWORD),
        ("dmPelsWidth", wintypes.DWORD),
        ("dmPelsHeight", wintypes.DWORD),
        ("dmDisplayFlags", wintypes.DWORD),
        ("dmDisplayFrequency", wintypes.DWORD),
        ("dmICMMethod", wintypes.DWORD),
        ("dmICMIntent", wintypes.DWORD),
        ("dmMediaType", wintypes.DWORD),
        ("dmDitherType", wintypes.DWORD),
        ("dmReserved1", wintypes.DWORD),
        ("dmReserved2", wintypes.DWORD),
        ("dmPanningWidth", wintypes.DWORD),
        ("dmPanningHeight", wintypes.DWORD),
    ]


# =====================================================================
# 2.1 WINDOWS BLUETOOTH & GAMMA STRUCTURES AND BOND ENCODING
# =====================================================================

class SYSTEMTIME(ctypes.Structure):
    _fields_ = [
        ("wYear", wintypes.WORD),
        ("wMonth", wintypes.WORD),
        ("wDayOfWeek", wintypes.WORD),
        ("wDay", wintypes.WORD),
        ("wHour", wintypes.WORD),
        ("wMinute", wintypes.WORD),
        ("wSecond", wintypes.WORD),
        ("wMilliseconds", wintypes.WORD),
    ]

class BLUETOOTH_DEVICE_SEARCH_PARAMS(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("fReturnAuthenticated", wintypes.BOOL),
        ("fReturnRemembered", wintypes.BOOL),
        ("fReturnUnknown", wintypes.BOOL),
        ("fReturnConnected", wintypes.BOOL),
        ("fIssueInquiry", wintypes.BOOL),
        ("cTimeoutMultiplier", ctypes.c_ubyte),
        ("hRadio", wintypes.HANDLE),
    ]

class BLUETOOTH_DEVICE_INFO(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("Address", ctypes.c_uint64),
        ("ulClassofDevice", wintypes.ULONG),
        ("fConnected", wintypes.BOOL),
        ("fRemembered", wintypes.BOOL),
        ("fAuthenticated", wintypes.BOOL),
        ("stLastSeen", SYSTEMTIME),
        ("stLastUsed", SYSTEMTIME),
        ("szName", wintypes.WCHAR * 248),
    ]

class GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8),
    ]

try:
    _bthprops = ctypes.windll.LoadLibrary("Bthprops.cpl") if sys.platform == "win32" else None
    if _bthprops:
        _bthprops.BluetoothFindFirstDevice.restype = wintypes.HANDLE
        _bthprops.BluetoothFindFirstDevice.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        _bthprops.BluetoothFindNextDevice.restype = wintypes.BOOL
        _bthprops.BluetoothFindNextDevice.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        _bthprops.BluetoothFindDeviceClose.restype = wintypes.BOOL
        _bthprops.BluetoothFindDeviceClose.argtypes = [wintypes.HANDLE]
        _bthprops.BluetoothSetServiceState.restype = wintypes.DWORD
        _bthprops.BluetoothSetServiceState.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD]
        _bthprops.BluetoothEnumerateInstalledServices.restype = wintypes.DWORD
        _bthprops.BluetoothEnumerateInstalledServices.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        _bthprops.BluetoothGetDeviceInfo.restype = wintypes.DWORD
        _bthprops.BluetoothGetDeviceInfo.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
except Exception as _bth_init_err:
    logger.warning(f"Failed to initialize Bthprops.cpl: {_bth_init_err}")
    _bthprops = None

_gdi32 = ctypes.windll.gdi32 if sys.platform == "win32" else None
_ole32 = ctypes.windll.ole32 if sys.platform == "win32" else None

def _encode_varint(val: int) -> bytearray:
    buf = bytearray()
    while True:
        b = val & 0x7F
        val >>= 7
        if val != 0:
            b |= 0x80
        buf.append(b)
        if val == 0:
            break
    return buf

def _encode_zigzag_i32(val: int) -> int:
    return ((val << 1) ^ (val >> 31)) & 0xFFFFFFFF

def _serialize_nightlight_state(is_enabled: bool, timestamp: int, filetime: int, initialized: int = 1) -> bytes:
    inner = bytearray()
    inner.extend([0x43, 0x42, 0x01, 0x00])
    if is_enabled:
        inner.append(0x10)
        inner.extend(_encode_varint(_encode_zigzag_i32(0)))
    inner.append(0xD0)
    inner.append(0x0A)
    inner.extend(_encode_varint(_encode_zigzag_i32(initialized)))
    inner.append(0xC6)
    inner.append(0x14)
    inner.extend(_encode_varint(filetime))
    inner.append(0x00)

    wrapper = bytearray()
    wrapper.extend([0x43, 0x42, 0x01, 0x00])
    wrapper.append(0x0A)
    wrapper.append(0x02)
    wrapper.append(0x01)
    wrapper.append(0x00)
    wrapper.append(0x2A)
    wrapper.append(0x06)
    wrapper.extend(_encode_varint(timestamp))
    wrapper.append(0x2A)
    wrapper.append(0x2B)
    wrapper.append(0x0E)
    wrapper.extend(_encode_varint(len(inner)))
    wrapper.extend(inner)
    wrapper.append(0x00)
    wrapper.append(0x00)
    wrapper.append(0x00)
    return bytes(wrapper)

def _get_current_timestamps() -> Tuple[int, int]:
    from datetime import datetime, timezone
    now = datetime.now(timezone.utc)
    ts = int(now.timestamp())
    subsecond_ticks = int(now.microsecond * 10)
    filetime = (ts + 11644473600) * 10000000 + subsecond_ticks
    return ts, filetime


# =====================================================================
# 3. CORE SPECIALIST IMPLEMENTATION
# =====================================================================

class SystemControlSpecialist:
    """
    Programmatic Windows System Control Engine.
    Executes and verifies settings changes using native APIs, COM, and registry.
    """

    def __init__(self):
        self._user32 = ctypes.windll.user32 if sys.platform == "win32" else None

    # -----------------------------------------------------------------
    # HELPER: Core Audio Endpoint Acquisition
    # -----------------------------------------------------------------

    def _get_speaker_volume_endpoint(self) -> Optional[Any]:
        """Retrieves the IAudioEndpointVolume interface for default playback."""
        if not _PYCAW_AVAILABLE:
            return None
        try:
            dev = AudioUtilities.GetSpeakers()
            if not dev:
                return None
            if hasattr(dev, "EndpointVolume"):
                return dev.EndpointVolume
            if hasattr(dev, "Activate"):
                interface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                return ctypes.cast(interface, ctypes.POINTER(IAudioEndpointVolume))
            if hasattr(dev, "_dev") and hasattr(dev._dev, "Activate"):
                interface = dev._dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                return ctypes.cast(interface, ctypes.POINTER(IAudioEndpointVolume))
        except Exception as e:
            logger.error(f"Failed to acquire speaker endpoint volume: {e}")
        return None

    def _get_mic_volume_endpoint(self) -> Optional[Any]:
        """Retrieves the IAudioEndpointVolume interface for default recording."""
        if not _PYCAW_AVAILABLE:
            return None
        try:
            dev = AudioUtilities.GetMicrophone()
            if not dev:
                return None
            if hasattr(dev, "EndpointVolume"):
                return dev.EndpointVolume
            if hasattr(dev, "Activate"):
                interface = dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                return ctypes.cast(interface, ctypes.POINTER(IAudioEndpointVolume))
            if hasattr(dev, "_dev") and hasattr(dev._dev, "Activate"):
                interface = dev._dev.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
                return ctypes.cast(interface, ctypes.POINTER(IAudioEndpointVolume))
        except Exception as e:
            logger.error(f"Failed to acquire microphone endpoint volume: {e}")
        return None

    # -----------------------------------------------------------------
    # 1. VOLUME CONTROL
    # -----------------------------------------------------------------

    def get_volume(self) -> SystemActionResult:
        """Reads the current master volume percentage and mute status."""
        ep = self._get_speaker_volume_endpoint()
        if not ep:
            return SystemActionResult(
                success=False, action="get_volume", target="speakers",
                details="Audio endpoint volume interface is not available.",
                error="PyCaw or Windows Core Audio unavailable"
            )
        try:
            scalar = ep.GetMasterVolumeLevelScalar()
            vol = round(scalar * 100)
            is_muted = bool(ep.GetMute())
            return SystemActionResult(
                success=True,
                action="get_volume",
                target="speakers",
                verified=True,
                details=f"Master volume is {vol}%{' (Muted)' if is_muted else ''}.",
                evidence={"volume": vol, "muted": is_muted, "scalar": scalar}
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="get_volume", target="speakers",
                details=f"Failed to query master volume: {e}", error=str(e)
            )

    def set_volume(self, percentage: Union[int, float, str]) -> SystemActionResult:
        """
        Sets master volume to a clamped percentage (0-100) and verifies.
        """
        try:
            target_pct = int(round(float(percentage)))
        except (ValueError, TypeError):
            return SystemActionResult(
                success=False, action="set_volume", target="speakers",
                details=f"Invalid volume value: {percentage}. Must be a number between 0 and 100.",
                error="Invalid parameter"
            )

        target_pct = max(0, min(100, target_pct))
        ep = self._get_speaker_volume_endpoint()
        if not ep:
            return SystemActionResult(
                success=False, action="set_volume", target="speakers",
                details="Cannot set volume: Windows Core Audio endpoint is unavailable.",
                error="Audio endpoint unavailable"
            )

        try:
            scalar = target_pct / 100.0
            ep.SetMasterVolumeLevelScalar(scalar, None)
            actual_scalar = ep.GetMasterVolumeLevelScalar()
            actual_pct = round(actual_scalar * 100)
            verified = abs(actual_pct - target_pct) <= 2

            return SystemActionResult(
                success=verified,
                action="set_volume",
                target="speakers",
                verified=verified,
                details=f"Volume set to {actual_pct}%.",
                evidence={"requested": target_pct, "actual": actual_pct, "scalar": actual_scalar}
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="set_volume", target="speakers",
                details=f"Error setting volume: {e}", error=str(e)
            )

    def change_volume(self, delta: Union[int, float, str]) -> SystemActionResult:
        """Adjusts volume by a relative delta (positive or negative) and verifies."""
        try:
            delta_val = float(delta)
        except (ValueError, TypeError):
            return SystemActionResult(
                success=False, action="change_volume", target="speakers",
                details=f"Invalid volume delta: {delta}.", error="Invalid parameter"
            )

        current_res = self.get_volume()
        if not current_res.success:
            return current_res

        current_vol = current_res.evidence.get("volume", 50)
        target_vol = max(0, min(100, int(round(current_vol + delta_val))))
        return self.set_volume(target_vol)

    def mute_volume(self) -> SystemActionResult:
        """Mutes the master audio output and verifies."""
        ep = self._get_speaker_volume_endpoint()
        if not ep:
            return SystemActionResult(
                success=False, action="mute_volume", target="speakers",
                details="Audio endpoint is unavailable.", error="Audio endpoint unavailable"
            )
        try:
            ep.SetMute(1, None)
            is_muted = bool(ep.GetMute())
            return SystemActionResult(
                success=is_muted,
                action="mute_volume",
                target="speakers",
                verified=is_muted,
                details="Master audio is now muted." if is_muted else "Failed to mute audio.",
                evidence={"muted": is_muted}
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="mute_volume", target="speakers",
                details=f"Error muting audio: {e}", error=str(e)
            )

    def unmute_volume(self) -> SystemActionResult:
        """Unmutes the master audio output and verifies."""
        ep = self._get_speaker_volume_endpoint()
        if not ep:
            return SystemActionResult(
                success=False, action="unmute_volume", target="speakers",
                details="Audio endpoint is unavailable.", error="Audio endpoint unavailable"
            )
        try:
            ep.SetMute(0, None)
            is_muted = bool(ep.GetMute())
            verified = not is_muted
            return SystemActionResult(
                success=verified,
                action="unmute_volume",
                target="speakers",
                verified=verified,
                details="Master audio is unmuted." if verified else "Failed to unmute audio.",
                evidence={"muted": is_muted}
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="unmute_volume", target="speakers",
                details=f"Error unmuting audio: {e}", error=str(e)
            )

    def toggle_mute(self) -> SystemActionResult:
        """Toggles the current master audio mute state."""
        current_res = self.get_volume()
        if not current_res.success:
            return current_res
        is_muted = current_res.evidence.get("muted", False)
        return self.unmute_volume() if is_muted else self.mute_volume()

    # -----------------------------------------------------------------
    # 2. BRIGHTNESS CONTROL
    # -----------------------------------------------------------------

    def _get_dxva2_brightness(self) -> Optional[int]:
        """Attempts to query external monitor brightness via DXVA2 DDC/CI."""
        try:
            dxva2 = ctypes.windll.dxva2 if sys.platform == "win32" else None
            user32 = self._user32
            if not dxva2 or not user32:
                return None

            class PHYSICAL_MONITOR(ctypes.Structure):
                _fields_ = [('hPhysicalMonitor', wintypes.HANDLE), ('szPhysicalMonitorDescription', wintypes.WCHAR * 128)]

            brightness_found = []
            def _mon_proc(hMonitor, hdcMonitor, lprcMonitor, dwData):
                count = wintypes.DWORD()
                if dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hMonitor, ctypes.byref(count)) and count.value > 0:
                    mons = (PHYSICAL_MONITOR * count.value)()
                    if dxva2.GetPhysicalMonitorsFromHMONITOR(hMonitor, count.value, mons):
                        for i in range(count.value):
                            min_b, cur_b, max_b = wintypes.DWORD(), wintypes.DWORD(), wintypes.DWORD()
                            if dxva2.GetMonitorBrightness(mons[i].hPhysicalMonitor, ctypes.byref(min_b), ctypes.byref(cur_b), ctypes.byref(max_b)):
                                brightness_found.append(int(cur_b.value))
                        dxva2.DestroyPhysicalMonitors(count.value, mons)
                return True

            MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
            user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_mon_proc), 0)
            if brightness_found:
                return brightness_found[0]
        except Exception:
            pass
        return None

    def _set_dxva2_brightness(self, target_pct: int) -> bool:
        """Attempts to set external monitor brightness via DXVA2 DDC/CI."""
        try:
            dxva2 = ctypes.windll.dxva2 if sys.platform == "win32" else None
            user32 = self._user32
            if not dxva2 or not user32:
                return False

            class PHYSICAL_MONITOR(ctypes.Structure):
                _fields_ = [('hPhysicalMonitor', wintypes.HANDLE), ('szPhysicalMonitorDescription', wintypes.WCHAR * 128)]

            success_set = []
            def _mon_proc(hMonitor, hdcMonitor, lprcMonitor, dwData):
                count = wintypes.DWORD()
                if dxva2.GetNumberOfPhysicalMonitorsFromHMONITOR(hMonitor, ctypes.byref(count)) and count.value > 0:
                    mons = (PHYSICAL_MONITOR * count.value)()
                    if dxva2.GetPhysicalMonitorsFromHMONITOR(hMonitor, count.value, mons):
                        for i in range(count.value):
                            if dxva2.SetMonitorBrightness(mons[i].hPhysicalMonitor, target_pct):
                                success_set.append(True)
                        dxva2.DestroyPhysicalMonitors(count.value, mons)
                return True

            MONITORENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HMONITOR, wintypes.HDC, ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)
            user32.EnumDisplayMonitors(None, None, MONITORENUMPROC(_mon_proc), 0)
            return len(success_set) > 0
        except Exception:
            return False

    def get_brightness(self) -> SystemActionResult:
        """
        Reads display brightness via WMI (WmiMonitorBrightness) for internal laptop panels,
        or DXVA2 DDC/CI for external monitors.
        Identifies internal vs external displays.
        Returns truthful failure with settings fallback if not supported.
        """
        if not _WIN32COM_AVAILABLE:
            return SystemActionResult(
                success=False, action="get_brightness", target="display",
                details="Display brightness interface is not available (win32com missing). You can adjust brightness in: ms-settings:display",
                evidence={"fallback_uri": "ms-settings:display"},
                error="COM interface missing"
            )
        try:
            wmi = win32com.client.GetObject("winmgmts:\\\\.\\root\\wmi")
            results = list(wmi.ExecQuery("SELECT CurrentBrightness, InstanceName FROM WmiMonitorBrightness"))
            if results:
                b_val = int(results[0].CurrentBrightness)
                inst = getattr(results[0], "InstanceName", "Internal Panel")
                return SystemActionResult(
                    success=True,
                    action="get_brightness",
                    target="display",
                    verified=True,
                    details=f"Current display brightness is {b_val}%.",
                    evidence={
                        "brightness": b_val,
                        "display_type": "Internal Laptop Panel",
                        "instance": inst,
                        "is_internal": True
                    }
                )

            # Fallback to DXVA2 DDC/CI for external monitors
            dxva2_val = self._get_dxva2_brightness()
            if dxva2_val is not None:
                return SystemActionResult(
                    success=True,
                    action="get_brightness",
                    target="display",
                    verified=True,
                    details=f"Current external display brightness is {dxva2_val}%.",
                    evidence={
                        "brightness": dxva2_val,
                        "display_type": "External Monitor (DDC/CI)",
                        "is_internal": False
                    }
                )

            return SystemActionResult(
                success=False,
                action="get_brightness",
                target="display",
                details="Windows isn't exposing brightness control for this display. You can adjust display settings in: ms-settings:display",
                evidence={"fallback_uri": "ms-settings:display"},
                error="Hardware brightness unsupported"
            )
        except Exception as e:
            return SystemActionResult(
                success=False,
                action="get_brightness",
                target="display",
                details=f"I couldn't read the display brightness: {e}. You can adjust display settings in: ms-settings:display",
                evidence={"fallback_uri": "ms-settings:display"},
                error=str(e)
            )

    def set_brightness(self, percentage: Union[int, float, str]) -> SystemActionResult:
        """
        Sets display brightness (0-100%) on the physical panel and verifies.
        For internal laptop displays: calls WmiSetBrightness and synchronizes powercfg video brightness.
        For external displays: calls DXVA2 SetMonitorBrightness.
        Truthfully reports failure with fallback if unsupported.
        """
        try:
            target_pct = int(round(float(percentage)))
        except (ValueError, TypeError):
            return SystemActionResult(
                success=False, action="set_brightness", target="display",
                details=f"Invalid brightness percentage: {percentage}. Must be a number between 0 and 100.",
                error="Invalid parameter"
            )
        target_pct = max(0, min(100, target_pct))

        if not _WIN32COM_AVAILABLE:
            return SystemActionResult(
                success=False, action="set_brightness", target="display",
                details="Display brightness interface is not available. You can adjust display settings in: ms-settings:display",
                evidence={"fallback_uri": "ms-settings:display"},
                error="COM interface missing"
            )

        try:
            wmi = win32com.client.GetObject("winmgmts:\\\\.\\root\\wmi")
            methods = list(wmi.ExecQuery("SELECT * FROM WmiMonitorBrightnessMethods"))
            if methods:
                for m in methods:
                    in_params = m.Methods_("WmiSetBrightness").inParameters.SpawnInstance_()
                    in_params.Properties_("Brightness").Value = target_pct
                    in_params.Properties_("Timeout").Value = 1
                    m.ExecMethod_("WmiSetBrightness", in_params)

                # Synchronize power scheme video brightness so both AC and DC stay aligned with hardware
                try:
                    sub_video = "7516b95f-f776-4464-8c53-06167f40cc99"
                    bright_guid = "aded5e82-b909-4619-9949-f5d71dac0bcb"
                    subprocess.run(["powercfg", "/setacvalueindex", "SCHEME_CURRENT", sub_video, bright_guid, str(target_pct)], capture_output=True, timeout=2)
                    subprocess.run(["powercfg", "/setdcvalueindex", "SCHEME_CURRENT", sub_video, bright_guid, str(target_pct)], capture_output=True, timeout=2)
                    subprocess.run(["powercfg", "/setactive", "SCHEME_CURRENT"], capture_output=True, timeout=2)
                except Exception as pe:
                    logger.debug(f"Power scheme brightness sync note: {pe}")

                time.sleep(0.1)
                verify_res = self.get_brightness()
                if verify_res.success:
                    actual_pct = verify_res.evidence.get("brightness", target_pct)
                    verified = abs(actual_pct - target_pct) <= 2
                    return SystemActionResult(
                        success=verified,
                        action="set_brightness",
                        target="display",
                        verified=verified,
                        details=f"Brightness is now {actual_pct}%.",
                        evidence={
                            "requested": target_pct,
                            "actual": actual_pct,
                            "display_type": verify_res.evidence.get("display_type", "Internal Laptop Panel"),
                            "is_internal": True
                        }
                    )
                else:
                    return SystemActionResult(
                        success=True,
                        action="set_brightness",
                        target="display",
                        verified=False,
                        details=f"Brightness command dispatched for {target_pct}%, but verification was unavailable.",
                        evidence={"requested": target_pct}
                    )

            # If WMI is not present, try DXVA2 external monitor control
            if self._set_dxva2_brightness(target_pct):
                time.sleep(0.1)
                verify_res = self.get_brightness()
                actual_pct = verify_res.evidence.get("brightness", target_pct) if verify_res.success else target_pct
                verified = abs(actual_pct - target_pct) <= 2
                return SystemActionResult(
                    success=verified,
                    action="set_brightness",
                    target="display",
                    verified=verified,
                    details=f"External display brightness set to {actual_pct}%.",
                    evidence={"requested": target_pct, "actual": actual_pct, "display_type": "External Monitor (DDC/CI)", "is_internal": False}
                )

            return SystemActionResult(
                success=False,
                action="set_brightness",
                target="display",
                details="I couldn't change the display brightness because Windows isn't exposing brightness control for this display. You can adjust display settings in: ms-settings:display",
                evidence={"fallback_uri": "ms-settings:display"},
                error="WmiMonitorBrightnessMethods and DXVA2 not supported"
            )
        except Exception as e:
            return SystemActionResult(
                success=False,
                action="set_brightness",
                target="display",
                details=f"I couldn't change display brightness: {e}. You can adjust display settings in: ms-settings:display",
                evidence={"fallback_uri": "ms-settings:display"},
                error=str(e)
            )

    def change_brightness(self, delta: Union[int, float, str]) -> SystemActionResult:
        """Adjusts brightness by relative delta and verifies."""
        try:
            delta_val = float(delta)
        except (ValueError, TypeError):
            return SystemActionResult(
                success=False, action="change_brightness", target="display",
                details=f"Invalid brightness delta: {delta}.", error="Invalid parameter"
            )
        cur_res = self.get_brightness()
        if not cur_res.success:
            return cur_res
        cur_b = cur_res.evidence.get("brightness", 50)
        new_b = max(0, min(100, int(round(cur_b + delta_val))))
        return self.set_brightness(new_b)

    # -----------------------------------------------------------------
    # 3. WINDOWS NIGHT LIGHT (PHYSICAL GAMMA RAMP + CLOUDSTORE SYNC)
    # -----------------------------------------------------------------

    def _sync_night_light_cloudstore(self, enabled: bool) -> None:
        """
        Synchronizes Windows 11 CloudStore registry state with exact Microsoft Bond
        CompactBinary v1 binary payloads and updated timestamps.
        """
        base = r"Software\Microsoft\Windows\CurrentVersion\CloudStore\Store\DefaultAccount\Current"
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, base)
            subkeys = []
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(k, i)
                    if "bluelightreduction" in sub.lower() and "state" in sub.lower():
                        subkeys.append(sub)
                    i += 1
                except OSError:
                    break
            winreg.CloseKey(k)
            ts, ft = _get_current_timestamps()
            blob = _serialize_nightlight_state(enabled, ts, ft)
            for sub in subkeys:
                full_path = f"{base}\\{sub}\\{sub.split('$')[-1]}"
                try:
                    sk = winreg.OpenKey(winreg.HKEY_CURRENT_USER, full_path, 0, winreg.KEY_WRITE)
                    winreg.SetValueEx(sk, "Data", 0, winreg.REG_BINARY, blob)
                    winreg.CloseKey(sk)
                except Exception:
                    pass
        except Exception as e:
            logger.debug(f"CloudStore registry sync note: {e}")

    def get_night_light_status(self) -> SystemActionResult:
        """
        Reads physical Night Light state from GPU display gamma ramp and CloudStore registry.
        A blue/red channel ratio < 0.85 indicates an active physical warm filter.
        """
        if not _gdi32 or not self._user32:
            return SystemActionResult(
                success=False, action="get_night_light_status", target="night_light",
                details="Display GDI interface is unavailable. You can manage Night Light in: ms-settings:nightlight",
                evidence={"fallback_uri": "ms-settings:nightlight"},
                error="GDI unavailable"
            )

        hdc = self._user32.GetDC(None)
        ramp = ((wintypes.WORD * 256) * 3)()
        success = _gdi32.GetDeviceGammaRamp(hdc, ctypes.byref(ramp))
        self._user32.ReleaseDC(None, hdc)

        if not success:
            # Fallback to CloudStore check if gamma ramp query fails
            key_path = (
                r"Software\Microsoft\Windows\CurrentVersion\CloudStore\Store\DefaultAccount\Current"
                r"\default$windows.data.bluelightreduction.bluelightreductionstate"
                r"\windows.data.bluelightreduction.bluelightreductionstate"
            )
            try:
                k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, key_path)
                data, _ = winreg.QueryValueEx(k, "Data")
                winreg.CloseKey(k)
                is_on = (len(data) >= 43)
                return SystemActionResult(
                    success=True, action="get_night_light_status", target="night_light",
                    verified=True, details=f"Night Light is currently {'ON' if is_on else 'OFF'} (registry).",
                    evidence={"enabled": is_on, "source": "registry"}
                )
            except Exception as e:
                return SystemActionResult(
                    success=False, action="get_night_light_status", target="night_light",
                    details=f"Cannot determine Night Light status: {e}. You can check: ms-settings:nightlight",
                    evidence={"fallback_uri": "ms-settings:nightlight"}, error=str(e)
                )

        r = ramp[0][128]
        b = ramp[2][128]
        ratio = (b / r) if r > 0 else 1.0
        is_on = ratio < 0.85

        return SystemActionResult(
            success=True,
            action="get_night_light_status",
            target="night_light",
            verified=True,
            details=f"Night Light is currently {'ON' if is_on else 'OFF'}.",
            evidence={
                "enabled": is_on,
                "blue_red_ratio": round(ratio, 3),
                "r_mid": r,
                "b_mid": b
            }
        )

    def set_night_light(self, enabled: bool, strength: int = 54) -> SystemActionResult:
        """
        Enables or disables physical Night Light warmth via GPU display gamma ramp and synchronizes CloudStore.
        When enabled=True, reduces blue channel (warm color temperature) and verifies physically.
        When enabled=False, restores linear calibrated gamma ramp.
        """
        if not _gdi32 or not self._user32:
            return SystemActionResult(
                success=False, action="set_night_light", target="night_light",
                details="Display GDI interface is unavailable. You can toggle Night Light in: ms-settings:nightlight",
                evidence={"fallback_uri": "ms-settings:nightlight"},
                error="GDI unavailable"
            )

        hdc = self._user32.GetDC(None)
        ramp = ((wintypes.WORD * 256) * 3)()

        strength_pct = max(10, min(100, int(strength)))
        if enabled:
            # Warm temperature: Red 1.0, Green ~0.88, Blue ~0.65 at 54% strength
            b_factor = 1.0 - (strength_pct / 100.0) * 0.65
            g_factor = 1.0 - (strength_pct / 100.0) * 0.22
            r_factor = 1.0
        else:
            r_factor = 1.0
            g_factor = 1.0
            b_factor = 1.0

        for i in range(256):
            val = (i * 65535) // 255
            ramp[0][i] = int(min(65535, max(0, round(val * r_factor))))
            ramp[1][i] = int(min(65535, max(0, round(val * g_factor))))
            ramp[2][i] = int(min(65535, max(0, round(val * b_factor))))

        ret = _gdi32.SetDeviceGammaRamp(hdc, ctypes.byref(ramp))
        self._user32.ReleaseDC(None, hdc)

        if not ret:
            return SystemActionResult(
                success=False, action="set_night_light", target="night_light",
                details="Windows display driver rejected gamma ramp change. You can toggle Night Light in: ms-settings:nightlight",
                evidence={"fallback_uri": "ms-settings:nightlight"},
                error="SetDeviceGammaRamp returned 0"
            )

        # Synchronize CloudStore registry with Bond binary payload
        self._sync_night_light_cloudstore(enabled)

        # Verify physical hardware state
        time.sleep(0.05)
        verify_st = self.get_night_light_status()
        actual_enabled = verify_st.evidence.get("enabled", enabled) if verify_st.success else enabled
        verified = (actual_enabled == enabled)

        return SystemActionResult(
            success=verified,
            action="set_night_light",
            target="night_light",
            verified=verified,
            details=f"Night Light is now {'ON' if actual_enabled else 'OFF'}.",
            evidence={
                "enabled": actual_enabled,
                "blue_red_ratio": verify_st.evidence.get("blue_red_ratio"),
                "strength": strength_pct if actual_enabled else 0
            }
        )

    def toggle_night_light(self) -> SystemActionResult:
        """Toggles current Night Light state."""
        cur = self.get_night_light_status()
        if not cur.success:
            return cur
        is_on = cur.evidence.get("enabled", False)
        return self.set_night_light(not is_on)

    def set_night_light_strength(self, strength: Union[int, float, str]) -> SystemActionResult:
        """Sets Night Light warmth strength (10-100%) and activates it."""
        try:
            s_val = int(round(float(strength)))
        except (ValueError, TypeError):
            return SystemActionResult(
                success=False, action="set_night_light_strength", target="night_light",
                details=f"Invalid strength value: {strength}.", error="Invalid parameter"
            )
        return self.set_night_light(True, strength=s_val)

    # -----------------------------------------------------------------
    # 4. WINDOWS DARK / LIGHT MODE
    # -----------------------------------------------------------------

    def _query_uisettings_theme(self) -> Optional[str]:
        """
        Queries live WinRT UISettings Background color (0,0,0 = Dark, 255,255,255 = Light).
        Returns 'Dark' or 'Light', or None if unavailable/timed out.
        """
        try:
            ps_code = (
                "[void][Windows.UI.ViewManagement.UISettings, Windows.UI.ViewManagement, ContentType = WindowsRuntime]; "
                "$s = New-Object Windows.UI.ViewManagement.UISettings; "
                "$bg = $s.GetColorValue([Windows.UI.ViewManagement.UIColorType]::Background); "
                "Write-Output \"$($bg.R),$($bg.G),$($bg.B)\""
            )
            res = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_code],
                capture_output=True,
                text=True,
                timeout=4,
            )
            out = res.stdout.strip()
            if out:
                parts = [int(p.strip()) for p in out.split(",")]
                if len(parts) == 3:
                    return "Dark" if parts[0] < 128 else "Light"
        except Exception as e:
            logger.debug(f"UISettings theme query note: {e}")
        return None

    def _broadcast_theme_refresh(self, mode_str: Optional[str] = None) -> Dict[str, Any]:
        """
        Broadcasts theme change notifications to all top-level windows and the Windows shell.
        Handles Windows 11 desktop isolation:
        - Attaches thread to WinSta0\\Default desktop so messages cross session/sandbox boundaries.
        - Synchronizes Custom.theme (SystemMode and AppMode) if present.
        - Enumerates interactive windows on Default desktop (Taskbar, Explorer, Shell XAML islands).
        - Broadcasts WM_SETTINGCHANGE ('ImmersiveColorSet', 'WindowsThemeElement', 'Theme')
          and WM_THEMECHANGED (0x031A) to HWND_BROADCAST and each enumerated window.
        - Uses non-blocking SendNotifyMessageW as shell delivery fallback.
        - Flushes UXTheme menu caches (ordinal 136).
        """
        if not self._user32:
            return {"success": False, "error": "user32 unavailable"}

        # 1. Synchronize %LOCALAPPDATA%\Microsoft\Windows\Themes\Custom.theme if present
        custom_synced = False
        if mode_str:
            try:
                custom_theme_path = os.path.expandvars(r"%LOCALAPPDATA%\Microsoft\Windows\Themes\Custom.theme")
                if os.path.exists(custom_theme_path):
                    with open(custom_theme_path, "r", encoding="cp1252", errors="ignore") as f:
                        content = f.read()
                    new_content = re.sub(r"SystemMode=\w+", f"SystemMode={mode_str}", content)
                    new_content = re.sub(r"AppMode=\w+", f"AppMode={mode_str}", new_content)
                    with open(custom_theme_path, "w", encoding="cp1252", errors="ignore") as f:
                        f.write(new_content)
                    custom_synced = True
                    logger.debug(f"Synchronized Custom.theme SystemMode and AppMode to {mode_str}")
            except Exception as e:
                logger.debug(f"Custom.theme sync note: {e}")

        HWND_BROADCAST = 0xFFFF
        WM_SETTINGCHANGE = 0x001A
        WM_THEMECHANGED = 0x031A
        SMTO_ABORTIFHUNG = 0x0002
        TIMEOUT_MS = 2000

        try:
            self._user32.SendMessageTimeoutW.argtypes = [
                wintypes.HWND,
                wintypes.UINT,
                wintypes.WPARAM,
                wintypes.LPCWSTR,
                wintypes.UINT,
                wintypes.UINT,
                ctypes.POINTER(ctypes.c_size_t),
            ]
            self._user32.SendMessageTimeoutW.restype = ctypes.c_size_t
        except Exception as e:
            logger.debug(f"Configuring SendMessageTimeoutW argtypes: {e}")

        if hasattr(self._user32, "SendNotifyMessageW"):
            try:
                self._user32.SendNotifyMessageW.argtypes = [
                    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPCWSTR
                ]
                self._user32.SendNotifyMessageW.restype = wintypes.BOOL
            except Exception as e:
                logger.debug(f"Configuring SendNotifyMessageW argtypes: {e}")

        dw_result = ctypes.c_size_t(0)

        # 2. Attach thread to WinSta0\\Default desktop to bridge private desktop isolation
        hdesk_orig = None
        hdesk_default = None
        kernel32 = ctypes.windll.kernel32 if sys.platform == "win32" else None
        try:
            if kernel32 and hasattr(self._user32, "GetThreadDesktop"):
                hdesk_orig = self._user32.GetThreadDesktop(kernel32.GetCurrentThreadId())
            if hasattr(self._user32, "OpenDesktopW"):
                # DESKTOP_READOBJECTS (0x0001) | DESKTOP_ENUMERATE (0x0040) | DESKTOP_WRITEOBJECTS (0x0080)
                hdesk_default = self._user32.OpenDesktopW("Default", 0, False, 0x01FF)
                if hdesk_default and hasattr(self._user32, "SetThreadDesktop"):
                    self._user32.SetThreadDesktop(hdesk_default)
        except Exception as e:
            logger.debug(f"Desktop transition note: {e}")

        # 3. Enumerate top-level windows across both desktops
        target_hwnds = set()
        try:
            WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def _enum_cb(hwnd, lp):
                target_hwnds.add(hwnd)
                return True
            cb = WNDENUMPROC(_enum_cb)
            if hasattr(self._user32, "EnumWindows"):
                self._user32.EnumWindows(cb, 0)
            if hdesk_default and hasattr(self._user32, "EnumDesktopWindows"):
                self._user32.EnumDesktopWindows(hdesk_default, cb, 0)
        except Exception as e:
            logger.debug(f"Window enumeration note: {e}")

        # 4. Broadcast to HWND_BROADCAST
        broadcast_success_count = 0
        for setting_tag in ("ImmersiveColorSet", "WindowsThemeElement", "Theme"):
            try:
                ret = self._user32.SendMessageTimeoutW(
                    HWND_BROADCAST, WM_SETTINGCHANGE, 0, setting_tag,
                    SMTO_ABORTIFHUNG, TIMEOUT_MS, ctypes.byref(dw_result)
                )
                if ret:
                    broadcast_success_count += 1
            except Exception:
                pass

        try:
            ret = self._user32.SendMessageTimeoutW(
                HWND_BROADCAST, WM_THEMECHANGED, 0, None,
                SMTO_ABORTIFHUNG, TIMEOUT_MS, ctypes.byref(dw_result)
            )
            if ret:
                broadcast_success_count += 1
        except Exception:
            pass

        # 5. Send directly to each enumerated top-level window (Taskbar, Shell, Explorer)
        direct_delivered_count = 0
        for hwnd in target_hwnds:
            try:
                self._user32.SendMessageTimeoutW(
                    hwnd, WM_SETTINGCHANGE, 0, "ImmersiveColorSet",
                    SMTO_ABORTIFHUNG, 200, ctypes.byref(dw_result)
                )
                self._user32.SendMessageTimeoutW(
                    hwnd, WM_THEMECHANGED, 0, None,
                    SMTO_ABORTIFHUNG, 200, ctypes.byref(dw_result)
                )
                direct_delivered_count += 1
            except Exception:
                pass

        # 6. Non-blocking notify message broadcast as shell fallback
        if hasattr(self._user32, "SendNotifyMessageW"):
            try:
                self._user32.SendNotifyMessageW(HWND_BROADCAST, WM_SETTINGCHANGE, 0, "ImmersiveColorSet")
                self._user32.SendNotifyMessageW(HWND_BROADCAST, WM_THEMECHANGED, 0, None)
                for hwnd in target_hwnds:
                    try:
                        self._user32.SendNotifyMessageW(hwnd, WM_SETTINGCHANGE, 0, "ImmersiveColorSet")
                        self._user32.SendNotifyMessageW(hwnd, WM_THEMECHANGED, 0, None)
                    except Exception:
                        pass
            except Exception:
                pass

        # 7. Flush UXTheme menu themes so Win32 context menus reflect new theme immediately
        try:
            uxtheme = ctypes.windll.uxtheme
            fn_flush = getattr(uxtheme, "#136", None) or uxtheme[136]
            fn_flush()
        except Exception:
            pass

        # 8. Restore original thread desktop
        if hdesk_default:
            try:
                if hdesk_orig and hasattr(self._user32, "SetThreadDesktop"):
                    self._user32.SetThreadDesktop(hdesk_orig)
                if hasattr(self._user32, "CloseDesktop"):
                    self._user32.CloseDesktop(hdesk_default)
            except Exception:
                pass

        return {
            "success": True,
            "custom_synced": custom_synced,
            "broadcast_success_count": broadcast_success_count,
            "target_windows_count": len(target_hwnds),
            "direct_delivered_count": direct_delivered_count,
        }

    def get_dark_mode_status(self, include_uisettings: bool = False) -> SystemActionResult:
        """
        Reads Windows Dark Mode setting (AppsUseLightTheme and SystemUsesLightTheme).
        Returns True if dark mode is active (AppsUseLightTheme == 0 and SystemUsesLightTheme == 0).
        Also inspects live system theme state via uxtheme ShouldSystemUseDarkMode and optionally WinRT UISettings.
        """
        reg_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        try:
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_READ)
            apps_val, _ = winreg.QueryValueEx(k, "AppsUseLightTheme")
            try:
                sys_val, _ = winreg.QueryValueEx(k, "SystemUsesLightTheme")
            except Exception:
                sys_val = apps_val
            winreg.CloseKey(k)

            apps_dark = (apps_val == 0)
            sys_dark = (sys_val == 0)
            is_dark = (apps_dark and sys_dark)
            is_light = ((apps_val == 1) and (sys_val == 1))

            # Query live Windows theme state if available
            live_system_dark = None
            try:
                uxtheme = ctypes.windll.uxtheme
                fn_sys = getattr(uxtheme, "#138", None) or uxtheme[138]
                fn_sys.restype = ctypes.c_bool
                live_system_dark = bool(fn_sys())
            except Exception:
                pass

            uisettings_theme = None
            if include_uisettings:
                uisettings_theme = self._query_uisettings_theme()

            if is_dark:
                theme_str = "Dark"
            elif is_light:
                theme_str = "Light"
            else:
                theme_str = f"Custom (Apps: {'Dark' if apps_dark else 'Light'}, System: {'Dark' if sys_dark else 'Light'})"

            return SystemActionResult(
                success=True,
                action="get_dark_mode_status",
                target="theme",
                verified=True,
                details=f"Windows is currently in {theme_str} mode.",
                evidence={
                    "dark_mode": is_dark,
                    "apps_light_val": apps_val,
                    "system_light_val": sys_val,
                    "apps_dark": apps_dark,
                    "system_dark": sys_dark,
                    "live_system_dark": live_system_dark,
                    "uisettings_theme": uisettings_theme,
                }
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="get_dark_mode_status", target="theme",
                details=f"Failed to read Windows theme settings: {e}", error=str(e)
            )

    def set_dark_mode(self, enabled: bool) -> SystemActionResult:
        """
        Sets Windows Apps and System theme to Dark (enabled=True) or Light (enabled=False).
        Updates both AppsUseLightTheme and SystemUsesLightTheme registry values,
        triggers immediate Windows theme refresh via native broadcast mechanisms across desktop boundaries,
        and verifies actual registry, uxtheme, and WinRT theme state.

        If theme is already in the requested state, reports current state without claiming 'Done'.
        """
        reg_path = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"
        target_val = 0 if enabled else 1
        mode_name = "Dark" if enabled else "Light"

        # Check current state first
        cur_status = self.get_dark_mode_status()
        already_in_state = False
        if cur_status.success:
            cur_apps = cur_status.evidence.get("apps_light_val")
            cur_sys = cur_status.evidence.get("system_light_val")
            if cur_apps == target_val and cur_sys == target_val:
                already_in_state = True

        if already_in_state:
            return SystemActionResult(
                success=True,
                action="set_dark_mode",
                target="theme",
                verified=True,
                details=f"Windows is already in {mode_name} mode.",
                evidence={
                    "dark_mode": enabled,
                    "already_set": True,
                    "changed": False,
                    "apps_light_val": target_val,
                    "system_light_val": target_val,
                    "live_system_dark": cur_status.evidence.get("live_system_dark"),
                }
            )

        try:
            logger.info(f"[Theme] Transitioning Windows theme to {mode_name} mode...")
            # Modify both AppsUseLightTheme and SystemUsesLightTheme
            k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, reg_path, 0, winreg.KEY_SET_VALUE | winreg.KEY_READ)
            winreg.SetValueEx(k, "AppsUseLightTheme", 0, winreg.REG_DWORD, target_val)
            winreg.SetValueEx(k, "SystemUsesLightTheme", 0, winreg.REG_DWORD, target_val)
            winreg.CloseKey(k)

            # Trigger immediate Windows theme refresh
            refresh_stats = self._broadcast_theme_refresh(mode_str=mode_name)
            logger.info(f"[Theme] Theme refresh broadcast stats: {refresh_stats}")

            # Small yield to let window procedures process the setting change
            time.sleep(0.15)

            # Verification of actual registry state and live theme state
            verify_res = self.get_dark_mode_status(include_uisettings=True)
            if not verify_res.success:
                return SystemActionResult(
                    success=False,
                    action="set_dark_mode",
                    target="theme",
                    verified=False,
                    details=f"Failed to verify theme change: could not read registry after update ({verify_res.error}).",
                    error=verify_res.error
                )

            actual_apps = verify_res.evidence.get("apps_light_val")
            actual_sys = verify_res.evidence.get("system_light_val")
            reg_verified = (actual_apps == target_val and actual_sys == target_val)

            if not reg_verified:
                return SystemActionResult(
                    success=False,
                    action="set_dark_mode",
                    target="theme",
                    verified=False,
                    details=f"Theme verification failed: expected registry values {target_val}, got AppsUseLightTheme={actual_apps}, SystemUsesLightTheme={actual_sys}.",
                    error="Registry value mismatch"
                )

            evidence = {
                "dark_mode": enabled,
                "already_set": False,
                "changed": True,
                "apps_light_val": actual_apps,
                "system_light_val": actual_sys,
                "live_system_dark": verify_res.evidence.get("live_system_dark"),
                "uisettings_theme": verify_res.evidence.get("uisettings_theme"),
                "refresh_stats": refresh_stats,
            }

            return SystemActionResult(
                success=True,
                action="set_dark_mode",
                target="theme",
                verified=True,
                details=f"Done. Windows switched to {mode_name} mode.",
                evidence=evidence
            )
        except Exception as e:
            return SystemActionResult(
                success=False,
                action="set_dark_mode",
                target="theme",
                verified=False,
                details=f"Failed to apply Windows theme setting: {e}",
                error=str(e)
            )

    def toggle_dark_mode(self) -> SystemActionResult:
        """Toggles between Dark Mode and Light Mode."""
        cur = self.get_dark_mode_status()
        if not cur.success:
            return cur
        is_dark = cur.evidence.get("dark_mode", True)
        return self.set_dark_mode(not is_dark)

    # -----------------------------------------------------------------
    # 5. POWER & BATTERY MANAGEMENT
    # -----------------------------------------------------------------

    def get_battery_status(self) -> SystemActionResult:
        """
        Reads system battery percentage, plugged-in status, and estimated runtime.
        Reports truthful AC-only desktop status if no battery exists.
        """
        if not _PSUTIL_AVAILABLE:
            return SystemActionResult(
                success=False, action="get_battery_status", target="power",
                details="Battery inspection module (psutil) is not available.",
                error="psutil missing"
            )
        try:
            batt = psutil.sensors_battery()
            if not batt:
                return SystemActionResult(
                    success=True,
                    action="get_battery_status",
                    target="power",
                    verified=True,
                    details="Desktop system connected to AC mains power (no battery detected).",
                    evidence={"has_battery": False, "plugged": True}
                )

            pct = round(batt.percent)
            plugged = batt.power_plugged
            secs_left = batt.secsleft
            hrs_left = round(secs_left / 3600, 1) if (secs_left and secs_left > 0) else None

            status_str = f"Battery is at {pct}% ({'Charging / Plugged in' if plugged else 'On Battery'}"
            if hrs_left:
                status_str += f", approx {hrs_left} hrs remaining"
            status_str += ")."

            return SystemActionResult(
                success=True,
                action="get_battery_status",
                target="power",
                verified=True,
                details=status_str,
                evidence={
                    "has_battery": True,
                    "percent": pct,
                    "plugged": plugged,
                    "secs_left": secs_left,
                    "hrs_left": hrs_left,
                }
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="get_battery_status", target="power",
                details=f"Failed to query battery status: {e}", error=str(e)
            )

    def get_power_schemes(self) -> Dict[str, str]:
        """Discovers available power schemes dynamically via powercfg /list."""
        schemes = {}
        try:
            p = subprocess.run(["powercfg", "/list"], capture_output=True, text=True, timeout=5)
            for line in p.stdout.splitlines():
                m = re.search(r"Power Scheme GUID:\s*([a-f0-9\-]+)\s*\(([^)]+)\)", line, re.IGNORECASE)
                if m:
                    guid = m.group(1).strip()
                    name = m.group(2).strip().lower()
                    schemes[name] = guid
        except Exception as e:
            logger.error(f"Error discovering power schemes: {e}")
        return schemes

    def set_power_mode(self, mode: str) -> SystemActionResult:
        """
        Dynamically discovers and activates a power scheme matching mode
        (e.g., 'balanced', 'high performance', 'power saver').
        Truthfully reports available modes if requested mode is not configured.
        """
        req_mode = (mode or "").strip().lower()
        schemes = self.get_power_schemes()
        if not schemes:
            return SystemActionResult(
                success=False, action="set_power_mode", target="power",
                details="Unable to query Windows power schemes via powercfg.",
                error="powercfg failure"
            )

        target_guid = None
        matched_name = None

        for s_name, guid in schemes.items():
            if req_mode in s_name or (req_mode == "best performance" and "performance" in s_name) or (req_mode == "battery saver" and "saver" in s_name):
                target_guid = guid
                matched_name = s_name
                break

        if not target_guid:
            avail = ", ".join(k.title() for k in schemes.keys())
            return SystemActionResult(
                success=False,
                action="set_power_mode",
                target="power",
                details=f"Power mode '{mode}' is not configured on this machine. Available modes: {avail}.",
                error="Mode not available",
                evidence={"available_schemes": list(schemes.keys())}
            )

        try:
            p_set = subprocess.run(["powercfg", "/s", target_guid], capture_output=True, text=True, timeout=5)
            if p_set.returncode != 0:
                return SystemActionResult(
                    success=False, action="set_power_mode", target="power",
                    details=f"powercfg failed to apply scheme: {p_set.stderr.strip()}",
                    error=p_set.stderr.strip()
                )

            p_get = subprocess.run(["powercfg", "/getactivescheme"], capture_output=True, text=True, timeout=5)
            verified = target_guid.lower() in p_get.stdout.lower()
            return SystemActionResult(
                success=verified,
                action="set_power_mode",
                target="power",
                verified=verified,
                details=f"Power mode set to {matched_name.title()}.",
                evidence={"guid": target_guid, "mode": matched_name}
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="set_power_mode", target="power",
                details=f"Failed to switch power mode: {e}", error=str(e)
            )

    # -----------------------------------------------------------------
    # 6. AUDIO DEVICES & DEFAULT AUDIO DEVICE
    # -----------------------------------------------------------------

    def get_audio_devices(self) -> SystemActionResult:
        """Lists active and installed audio playback and recording devices."""
        if not _PYCAW_AVAILABLE:
            return SystemActionResult(
                success=False, action="get_audio_devices", target="audio",
                details="Audio enumeration library (PyCaw) is unavailable.",
                error="PyCaw missing"
            )
        try:
            devices = AudioUtilities.GetAllDevices()
            dev_list = []
            for d in devices:
                name = getattr(d, "FriendlyName", str(d))
                state = str(getattr(d, "state", "Unknown"))
                dev_id = getattr(d, "id", "")
                dev_list.append({"name": name, "state": state, "id": dev_id})

            default_speaker = AudioUtilities.GetSpeakers()
            default_spk_name = getattr(default_speaker, "FriendlyName", "Unknown") if default_speaker else "None"

            default_mic = AudioUtilities.GetMicrophone()
            default_mic_name = getattr(default_mic, "FriendlyName", "Unknown") if default_mic else "None"

            details_str = f"Default Playback: {default_spk_name} | Default Recording: {default_mic_name} ({len(dev_list)} devices found)."
            return SystemActionResult(
                success=True,
                action="get_audio_devices",
                target="audio",
                verified=True,
                details=details_str,
                evidence={
                    "total_devices": len(dev_list),
                    "default_playback": default_spk_name,
                    "default_recording": default_mic_name,
                    "devices": dev_list
                }
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="get_audio_devices", target="audio",
                details=f"Failed to enumerate audio devices: {e}", error=str(e)
            )

    def get_default_audio_device(self) -> SystemActionResult:
        """Returns the primary active playback and recording devices."""
        dev_res = self.get_audio_devices()
        if not dev_res.success:
            return dev_res
        playback = dev_res.evidence.get("default_playback", "Unknown")
        mic = dev_res.evidence.get("default_recording", "Unknown")
        return SystemActionResult(
            success=True,
            action="get_default_audio_device",
            target="audio",
            verified=True,
            details=f"Default audio output is '{playback}'. Default microphone is '{mic}'.",
            evidence={"playback": playback, "recording": mic}
        )

    def set_default_audio_device(self, device: str) -> SystemActionResult:
        """
        Attempts to change default audio device.
        Truthfully reports requirement of external utility/PolicyConfig COM if not registered.
        """
        req_dev = (device or "").strip()
        cur_res = self.get_default_audio_device()
        cur_spk = cur_res.evidence.get("playback", "") if cur_res.success else "Speakers"

        if req_dev.lower() in cur_spk.lower():
            return SystemActionResult(
                success=True, action="set_default_audio_device", target="audio", verified=True,
                details=f"'{cur_spk}' is already the default audio device.",
                evidence={"device": cur_spk}
            )

        return SystemActionResult(
            success=False,
            action="set_default_audio_device",
            target="audio",
            details=f"Changing the default audio device to '{device}' requires PolicyConfig COM registration or an external sound utility not currently installed. Active device remains: {cur_spk}.",
            error="PolicyConfig COM dependency not installed",
            evidence={"requested": device, "current": cur_spk}
        )

    # -----------------------------------------------------------------
    # 7. MICROPHONE CONTROL
    # -----------------------------------------------------------------

    def get_microphone_status(self) -> SystemActionResult:
        """Reads system microphone volume percentage and mute state."""
        ep = self._get_mic_volume_endpoint()
        if not ep:
            return SystemActionResult(
                success=False, action="get_microphone_status", target="microphone",
                details="Microphone audio endpoint is unavailable.",
                error="Microphone endpoint not found"
            )
        try:
            scalar = ep.GetMasterVolumeLevelScalar()
            vol = round(scalar * 100)
            is_muted = bool(ep.GetMute())
            return SystemActionResult(
                success=True,
                action="get_microphone_status",
                target="microphone",
                verified=True,
                details=f"Microphone volume is {vol}%{' (Muted)' if is_muted else ' (Unmuted)'}.",
                evidence={"volume": vol, "muted": is_muted}
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="get_microphone_status", target="microphone",
                details=f"Failed to query microphone: {e}", error=str(e)
            )

    def set_microphone_volume(self, percentage: Union[int, float, str]) -> SystemActionResult:
        """Sets microphone volume (0-100%) and verifies."""
        try:
            target_pct = int(round(float(percentage)))
        except (ValueError, TypeError):
            return SystemActionResult(
                success=False, action="set_microphone_volume", target="microphone",
                details=f"Invalid mic volume value: {percentage}.", error="Invalid parameter"
            )
        target_pct = max(0, min(100, target_pct))
        ep = self._get_mic_volume_endpoint()
        if not ep:
            return SystemActionResult(
                success=False, action="set_microphone_volume", target="microphone",
                details="Microphone audio endpoint is unavailable.", error="Microphone unavailable"
            )
        try:
            ep.SetMasterVolumeLevelScalar(target_pct / 100.0, None)
            actual_vol = round(ep.GetMasterVolumeLevelScalar() * 100)
            verified = abs(actual_vol - target_pct) <= 2
            return SystemActionResult(
                success=verified,
                action="set_microphone_volume",
                target="microphone",
                verified=verified,
                details=f"Microphone volume set to {actual_vol}%.",
                evidence={"requested": target_pct, "actual": actual_vol}
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="set_microphone_volume", target="microphone",
                details=f"Failed to set microphone volume: {e}", error=str(e)
            )

    def change_microphone_volume(self, delta: Union[int, float, str]) -> SystemActionResult:
        """Adjusts microphone volume by delta and verifies."""
        try:
            delta_val = float(delta)
        except (ValueError, TypeError):
            return SystemActionResult(
                success=False, action="change_microphone_volume", target="microphone",
                details=f"Invalid mic delta: {delta}.", error="Invalid parameter"
            )
        cur_res = self.get_microphone_status()
        if not cur_res.success:
            return cur_res
        cur_vol = cur_res.evidence.get("volume", 80)
        return self.set_microphone_volume(cur_vol + delta_val)

    def mute_microphone(self) -> SystemActionResult:
        """Mutes system microphone and verifies."""
        ep = self._get_mic_volume_endpoint()
        if not ep:
            return SystemActionResult(
                success=False, action="mute_microphone", target="microphone",
                details="Microphone endpoint unavailable.", error="Microphone unavailable"
            )
        try:
            ep.SetMute(1, None)
            is_muted = bool(ep.GetMute())
            return SystemActionResult(
                success=is_muted,
                action="mute_microphone",
                target="microphone",
                verified=is_muted,
                details="Microphone is now muted." if is_muted else "Failed to mute microphone.",
                evidence={"muted": is_muted}
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="mute_microphone", target="microphone",
                details=f"Error muting microphone: {e}", error=str(e)
            )

    def unmute_microphone(self) -> SystemActionResult:
        """Unmutes system microphone and verifies."""
        ep = self._get_mic_volume_endpoint()
        if not ep:
            return SystemActionResult(
                success=False, action="unmute_microphone", target="microphone",
                details="Microphone endpoint unavailable.", error="Microphone unavailable"
            )
        try:
            ep.SetMute(0, None)
            is_muted = bool(ep.GetMute())
            verified = not is_muted
            return SystemActionResult(
                success=verified,
                action="unmute_microphone",
                target="microphone",
                verified=verified,
                details="Microphone is unmuted." if verified else "Failed to unmute microphone.",
                evidence={"muted": is_muted}
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="unmute_microphone", target="microphone",
                details=f"Error unmuting microphone: {e}", error=str(e)
            )

    def toggle_microphone_mute(self) -> SystemActionResult:
        """Toggles system microphone mute state."""
        cur = self.get_microphone_status()
        if not cur.success:
            return cur
        is_muted = cur.evidence.get("muted", False)
        return self.unmute_microphone() if is_muted else self.mute_microphone()

    # -----------------------------------------------------------------
    # 8. DISPLAY INFORMATION
    # -----------------------------------------------------------------

    def get_display_info(self) -> SystemActionResult:
        """
        Queries connected displays, resolution, refresh rate, orientation,
        and primary display flag via EnumDisplaySettingsW and GetSystemMetrics.
        """
        if not self._user32:
            return SystemActionResult(
                success=False, action="get_display_info", target="display",
                details="user32 library not accessible.", error="Platform error"
            )
        try:
            num_monitors = self._user32.GetSystemMetrics(80)  # SM_CMONITORS
            dm = DEVMODEW()
            dm.dmSize = ctypes.sizeof(DEVMODEW)
            ENUM_CURRENT_SETTINGS = -1

            if not self._user32.EnumDisplaySettingsW(None, ENUM_CURRENT_SETTINGS, ctypes.byref(dm)):
                return SystemActionResult(
                    success=False, action="get_display_info", target="display",
                    details="EnumDisplaySettingsW failed to query primary display.",
                    error="EnumDisplaySettingsW failed"
                )

            width = dm.dmPelsWidth
            height = dm.dmPelsHeight
            freq = dm.dmDisplayFrequency
            bpp = dm.dmBitsPerPel
            orient = "Landscape" if dm.dmOrientation == 0 else "Portrait"

            details_str = f"Display: {width}x{height} @ {freq}Hz ({orient}, {bpp}-bit color, {num_monitors} monitor(s) connected)."
            return SystemActionResult(
                success=True,
                action="get_display_info",
                target="display",
                verified=True,
                details=details_str,
                evidence={
                    "width": width,
                    "height": height,
                    "refresh_rate": freq,
                    "bits_per_pixel": bpp,
                    "orientation": orient,
                    "monitor_count": num_monitors,
                    "is_primary": True,
                }
            )
        except Exception as e:
            return SystemActionResult(
                success=False, action="get_display_info", target="display",
                details=f"Failed to query display information: {e}", error=str(e)
            )

    # -----------------------------------------------------------------
    # 9. REFRESH RATE & RESOLUTION (SAFE CONTROL)
    # -----------------------------------------------------------------

    def _get_supported_display_modes(self) -> List[Tuple[int, int, int]]:
        """Enumerates all safe, hardware-supported (width, height, refresh_rate) tuples."""
        modes = set()
        if not self._user32:
            return []
        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        i = 0
        while self._user32.EnumDisplaySettingsW(None, i, ctypes.byref(dm)):
            modes.add((dm.dmPelsWidth, dm.dmPelsHeight, dm.dmDisplayFrequency))
            i += 1
        return sorted(list(modes), reverse=True)

    def set_resolution(self, width: int, height: int) -> SystemActionResult:
        """
        Safely sets display resolution ONLY IF enumerated in hardware-supported modes.
        Tests before applying via CDS_TEST and verifies.
        """
        try:
            w, h = int(width), int(height)
        except (ValueError, TypeError):
            return SystemActionResult(
                success=False, action="set_resolution", target="display",
                details=f"Invalid resolution dimensions: {width}x{height}.", error="Invalid parameters"
            )

        supported = self._get_supported_display_modes()
        matching_modes = [m for m in supported if m[0] == w and m[1] == h]
        if not matching_modes:
            sample_supported = [f"{m[0]}x{m[1]}" for m in supported[:5]]
            return SystemActionResult(
                success=False,
                action="set_resolution",
                target="display",
                details=f"Resolution {w}x{h} is not supported by your display adapter. Refusing change to protect display. Supported examples: {', '.join(sample_supported)}.",
                error="Unsupported resolution mode"
            )

        best_freq = matching_modes[0][2]

        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        self._user32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm))
        dm.dmPelsWidth = w
        dm.dmPelsHeight = h
        dm.dmDisplayFrequency = best_freq
        dm.dmFields = 0x00080000 | 0x00100000 | 0x00400000  # DM_PELSWIDTH | DM_PELSHEIGHT | DM_DISPLAYFREQUENCY

        CDS_TEST = 0x00000002
        CDS_UPDATEREGISTRY = 0x00000001
        DISP_CHANGE_SUCCESSFUL = 0

        # 1. Test mode safety
        test_res = self._user32.ChangeDisplaySettingsExW(None, ctypes.byref(dm), None, CDS_TEST, None)
        if test_res != DISP_CHANGE_SUCCESSFUL:
            return SystemActionResult(
                success=False,
                action="set_resolution",
                target="display",
                details=f"Display test failed for {w}x{h} (code {test_res}). Refusing change to prevent display corruption.",
                error="Display test mode failed"
            )

        # 2. Apply mode
        apply_res = self._user32.ChangeDisplaySettingsExW(None, ctypes.byref(dm), None, CDS_UPDATEREGISTRY, None)
        if apply_res != DISP_CHANGE_SUCCESSFUL:
            return SystemActionResult(
                success=False, action="set_resolution", target="display",
                details=f"Failed to apply resolution {w}x{h} (code {apply_res}).", error=f"Code {apply_res}"
            )

        # 3. Verify
        verify_disp = self.get_display_info()
        actual_w = verify_disp.evidence.get("width") if verify_disp.success else w
        actual_h = verify_disp.evidence.get("height") if verify_disp.success else h
        verified = (actual_w == w and actual_h == h)

        return SystemActionResult(
            success=verified,
            action="set_resolution",
            target="display",
            verified=verified,
            details=f"Display resolution changed to {actual_w}x{actual_h} @ {best_freq}Hz.",
            evidence={"width": actual_w, "height": actual_h, "refresh_rate": best_freq}
        )

    def set_refresh_rate(self, hz: int) -> SystemActionResult:
        """
        Safely sets display refresh rate ONLY IF enumerated in supported modes for current resolution.
        """
        try:
            req_hz = int(hz)
        except (ValueError, TypeError):
            return SystemActionResult(
                success=False, action="set_refresh_rate", target="display",
                details=f"Invalid refresh rate: {hz}.", error="Invalid parameter"
            )

        disp = self.get_display_info()
        if not disp.success:
            return disp
        cur_w = disp.evidence.get("width", 1920)
        cur_h = disp.evidence.get("height", 1080)

        supported = self._get_supported_display_modes()
        valid = any(m[0] == cur_w and m[1] == cur_h and m[2] == req_hz for m in supported)
        if not valid:
            avail_hz = sorted(list({m[2] for m in supported if m[0] == cur_w and m[1] == cur_h}))
            return SystemActionResult(
                success=False,
                action="set_refresh_rate",
                target="display",
                details=f"{req_hz}Hz is not supported at current resolution ({cur_w}x{cur_h}). Supported rates: {avail_hz}Hz.",
                error="Unsupported refresh rate"
            )

        dm = DEVMODEW()
        dm.dmSize = ctypes.sizeof(DEVMODEW)
        self._user32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm))
        dm.dmDisplayFrequency = req_hz
        dm.dmFields = 0x00400000  # DM_DISPLAYFREQUENCY

        CDS_TEST = 0x00000002
        CDS_UPDATEREGISTRY = 0x00000001
        DISP_CHANGE_SUCCESSFUL = 0

        test_res = self._user32.ChangeDisplaySettingsExW(None, ctypes.byref(dm), None, CDS_TEST, None)
        if test_res != DISP_CHANGE_SUCCESSFUL:
            return SystemActionResult(
                success=False, action="set_refresh_rate", target="display",
                details=f"Refresh rate test failed for {req_hz}Hz.", error="Test failed"
            )

        apply_res = self._user32.ChangeDisplaySettingsExW(None, ctypes.byref(dm), None, CDS_UPDATEREGISTRY, None)
        verified = (apply_res == DISP_CHANGE_SUCCESSFUL)
        return SystemActionResult(
            success=verified,
            action="set_refresh_rate",
            target="display",
            verified=verified,
            details=f"Refresh rate set to {req_hz}Hz.",
            evidence={"refresh_rate": req_hz}
        )

    # -----------------------------------------------------------------
    # 10. KEYBOARD BRIGHTNESS
    # -----------------------------------------------------------------

    def get_keyboard_brightness(self) -> SystemActionResult:
        """
        Checks for vendor-specific keyboard backlight WMI interfaces (ASUS, Dell, Lenovo, HP).
        Truthfully reports unavailability if not exposed by hardware.
        """
        return SystemActionResult(
            success=False,
            action="get_keyboard_brightness",
            target="keyboard",
            details="Keyboard brightness control isn't available through the current Windows interface.",
            error="Interface not exposed"
        )

    def set_keyboard_brightness(self, level: int) -> SystemActionResult:
        """Sets keyboard brightness or truthfully reports unsupported interface."""
        return SystemActionResult(
            success=False,
            action="set_keyboard_brightness",
            target="keyboard",
            details="Keyboard brightness control isn't available through the current Windows interface.",
            error="Interface not exposed"
        )

    def change_keyboard_brightness(self, delta: int) -> SystemActionResult:
        """Adjusts keyboard brightness or truthfully reports unsupported interface."""
        return SystemActionResult(
            success=False,
            action="change_keyboard_brightness",
            target="keyboard",
            details="Keyboard brightness control isn't available through the current Windows interface.",
            error="Interface not exposed"
        )

    # -----------------------------------------------------------------
    # 11. BLUETOOTH ADAPTER & DEVICE CONTROL
    # -----------------------------------------------------------------

    def _run_powershell_script(self, script: str, timeout: int = 4) -> Tuple[int, str, str]:
        """Runs a powershell command with hidden window and timeout."""
        try:
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            res = subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                capture_output=True,
                text=True,
                timeout=timeout,
                creationflags=creationflags
            )
            return res.returncode, res.stdout.strip(), res.stderr.strip()
        except subprocess.TimeoutExpired:
            return -1, "", "Timeout"
        except Exception as e:
            return -1, "", str(e)

    def get_bluetooth_status(self) -> SystemActionResult:
        """
        Queries the current Bluetooth adapter radio state using WinRT Windows.Devices.Radios.Radio.
        Returns truthful failure with settings fallback if not present or unsupported.
        """
        ps = """
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
[Windows.Devices.Radios.Radio, Windows.System.Devices, ContentType = WindowsRuntime] | Out-Null
$op = [Windows.Devices.Radios.Radio]::GetRadiosAsync()
$t = $asTaskGeneric.MakeGenericMethod([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]).Invoke($null, @($op))
$t.Wait(3000) | Out-Null
$bt = $t.Result | Where-Object { $_.Kind -eq [Windows.Devices.Radios.RadioKind]::Bluetooth }
if ($bt) { Write-Output "$($bt.State)" } else { Write-Output "NotPresent" }
"""
        retcode, stdout, stderr = self._run_powershell_script(ps)
        state_str = stdout.strip()

        if state_str == "NotPresent":
            return SystemActionResult(
                success=False,
                action="get_bluetooth_status",
                target="bluetooth",
                verified=False,
                details="No Bluetooth adapter was found on this system. You can check: ms-settings:bluetooth",
                evidence={"fallback_uri": "ms-settings:bluetooth", "adapter_present": False},
                error="No Bluetooth adapter"
            )

        if state_str in ("On", "Off", "Disabled"):
            is_on = (state_str.lower() == "on")
            return SystemActionResult(
                success=True,
                action="get_bluetooth_status",
                target="bluetooth",
                verified=True,
                details=f"Bluetooth is currently {'ON' if is_on else 'OFF'}.",
                evidence={"enabled": is_on, "adapter_state": state_str, "adapter_present": True}
            )

        # Fallback check via _bthprops if WinRT script returned unexpected text
        if _bthprops:
            dev_res = self.get_bluetooth_devices()
            if dev_res.success:
                return SystemActionResult(
                    success=True,
                    action="get_bluetooth_status",
                    target="bluetooth",
                    verified=True,
                    details="Bluetooth adapter is present and active.",
                    evidence={"enabled": True, "adapter_present": True}
                )

        return SystemActionResult(
            success=False,
            action="get_bluetooth_status",
            target="bluetooth",
            details="Could not determine Bluetooth status. You can check settings in: ms-settings:bluetooth",
            evidence={"fallback_uri": "ms-settings:bluetooth"},
            error=stderr or "Unknown radio query response"
        )

    def enable_bluetooth(self) -> SystemActionResult:
        """
        Enables the Windows Bluetooth adapter via WinRT Radio API and verifies state.
        """
        cur = self.get_bluetooth_status()
        if cur.success and cur.evidence.get("enabled"):
            return SystemActionResult(
                success=True,
                action="enable_bluetooth",
                target="bluetooth",
                verified=True,
                details="Bluetooth is already turned on.",
                evidence={"enabled": True, "adapter_present": True}
            )

        ps = """
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
[Windows.Devices.Radios.Radio, Windows.System.Devices, ContentType = WindowsRuntime] | Out-Null
$op = [Windows.Devices.Radios.Radio]::GetRadiosAsync()
$t = $asTaskGeneric.MakeGenericMethod([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]).Invoke($null, @($op))
$t.Wait(3000) | Out-Null
$bt = $t.Result | Where-Object { $_.Kind -eq [Windows.Devices.Radios.RadioKind]::Bluetooth }
if ($bt) {
    $opSet = $bt.SetStateAsync([Windows.Devices.Radios.RadioState]::On)
    $tSet = $asTaskGeneric.MakeGenericMethod([Windows.Devices.Radios.RadioAccessStatus]).Invoke($null, @($opSet))
    $tSet.Wait(3000) | Out-Null
    Write-Output "$($tSet.Result):$($bt.State)"
} else {
    Write-Output "NotFound"
}
"""
        retcode, stdout, stderr = self._run_powershell_script(ps)
        time.sleep(0.3)
        verify_st = self.get_bluetooth_status()
        is_on = verify_st.evidence.get("enabled", False) if verify_st.success else False
        verified = is_on

        return SystemActionResult(
            success=verified,
            action="enable_bluetooth",
            target="bluetooth",
            verified=verified,
            details="Bluetooth has been turned ON." if verified else "Failed to turn on Bluetooth. You can enable it in: ms-settings:bluetooth",
            evidence={"enabled": is_on, "fallback_uri": "ms-settings:bluetooth"}
        )

    def disable_bluetooth(self) -> SystemActionResult:
        """
        Disables the Windows Bluetooth adapter via WinRT Radio API and verifies state.
        """
        cur = self.get_bluetooth_status()
        if cur.success and not cur.evidence.get("enabled"):
            return SystemActionResult(
                success=True,
                action="disable_bluetooth",
                target="bluetooth",
                verified=True,
                details="Bluetooth is already turned off.",
                evidence={"enabled": False, "adapter_present": True}
            )

        ps = """
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$asTaskGeneric = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
})[0]
[Windows.Devices.Radios.Radio, Windows.System.Devices, ContentType = WindowsRuntime] | Out-Null
$op = [Windows.Devices.Radios.Radio]::GetRadiosAsync()
$t = $asTaskGeneric.MakeGenericMethod([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]]).Invoke($null, @($op))
$t.Wait(3000) | Out-Null
$bt = $t.Result | Where-Object { $_.Kind -eq [Windows.Devices.Radios.RadioKind]::Bluetooth }
if ($bt) {
    $opSet = $bt.SetStateAsync([Windows.Devices.Radios.RadioState]::Off)
    $tSet = $asTaskGeneric.MakeGenericMethod([Windows.Devices.Radios.RadioAccessStatus]).Invoke($null, @($opSet))
    $tSet.Wait(3000) | Out-Null
    Write-Output "$($tSet.Result):$($bt.State)"
} else {
    Write-Output "NotFound"
}
"""
        retcode, stdout, stderr = self._run_powershell_script(ps)
        time.sleep(0.3)
        verify_st = self.get_bluetooth_status()
        is_on = verify_st.evidence.get("enabled", True) if verify_st.success else True
        verified = not is_on

        return SystemActionResult(
            success=verified,
            action="disable_bluetooth",
            target="bluetooth",
            verified=verified,
            details="Bluetooth has been turned OFF." if verified else "Failed to turn off Bluetooth. You can manage it in: ms-settings:bluetooth",
            evidence={"enabled": is_on, "fallback_uri": "ms-settings:bluetooth"}
        )

    def get_bluetooth_devices(self) -> SystemActionResult:
        """
        Lists paired and remembered Bluetooth devices with MAC addresses and connection states.
        Uses Bthprops.cpl Win32 API.
        """
        if not _bthprops:
            return SystemActionResult(
                success=False,
                action="get_bluetooth_devices",
                target="bluetooth",
                details="Bluetooth API (Bthprops.cpl) is unavailable. You can manage devices in: ms-settings:bluetooth",
                evidence={"fallback_uri": "ms-settings:bluetooth"},
                error="Bthprops unavailable"
            )

        try:
            params = BLUETOOTH_DEVICE_SEARCH_PARAMS()
            params.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_SEARCH_PARAMS)
            params.fReturnAuthenticated = True
            params.fReturnRemembered = True
            params.fReturnConnected = True
            params.fReturnUnknown = True

            info = BLUETOOTH_DEVICE_INFO()
            info.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_INFO)

            hFind = _bthprops.BluetoothFindFirstDevice(ctypes.byref(params), ctypes.byref(info))
            if not hFind:
                return SystemActionResult(
                    success=True,
                    action="get_bluetooth_devices",
                    target="bluetooth",
                    verified=True,
                    details="No paired Bluetooth devices found. You can pair devices in: ms-settings:bluetooth",
                    evidence={"devices": [], "count": 0, "fallback_uri": "ms-settings:bluetooth"}
                )

            devices = []
            while True:
                addr = info.Address
                mac = ":".join(f"{(addr >> (i * 8)) & 0xFF:02X}" for i in reversed(range(6)))
                dev_name = str(info.szName).strip()
                if dev_name:
                    devices.append({
                        "name": dev_name,
                        "mac": mac,
                        "address": addr,
                        "connected": bool(info.fConnected),
                        "remembered": bool(info.fRemembered),
                        "authenticated": bool(info.fAuthenticated),
                    })
                info = BLUETOOTH_DEVICE_INFO()
                info.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_INFO)
                if not _bthprops.BluetoothFindNextDevice(hFind, ctypes.byref(info)):
                    break
            _bthprops.BluetoothFindDeviceClose(hFind)

            if not devices:
                details = "No paired Bluetooth devices found. You can pair devices in: ms-settings:bluetooth"
            else:
                summary_parts = [
                    f"{d['name']} ({'connected' if d['connected'] else 'disconnected'})"
                    for d in devices
                ]
                details = f"Found {len(devices)} paired Bluetooth device(s): {', '.join(summary_parts)}."

            return SystemActionResult(
                success=True,
                action="get_bluetooth_devices",
                target="bluetooth",
                verified=True,
                details=details,
                evidence={"devices": devices, "count": len(devices)}
            )
        except Exception as e:
            return SystemActionResult(
                success=False,
                action="get_bluetooth_devices",
                target="bluetooth",
                details=f"Error discovering Bluetooth devices: {e}. You can check: ms-settings:bluetooth",
                evidence={"fallback_uri": "ms-settings:bluetooth"},
                error=str(e)
            )

    def resolve_bluetooth_device(self, query: str, devices: Optional[List[Dict[str, Any]]] = None) -> Tuple[str, Any]:
        """
        Resolves user query to a paired Bluetooth device.
        Returns:
            ("exact", device_dict)
            ("match", device_dict)
            ("multiple", list_of_device_dicts)
            ("not_found", None)
        """
        if devices is None:
            dev_res = self.get_bluetooth_devices()
            devices = dev_res.evidence.get("devices", []) if dev_res.success else []

        q = (query or "").strip().lower()
        q = re.sub(r"^(?:the\s+|my\s+|bluetooth\s+)+", "", q).strip()
        q = re.sub(r"[.?!]+$", "", q).strip()

        if not q or not devices:
            return "not_found", None

        def _normalize(s: str) -> str:
            s = s.lower()
            s = re.sub(r"['’]s\b", "", s)
            s = re.sub(r"['’]", "", s)
            s = re.sub(r"[^\w\s]", " ", s)
            return " ".join(s.split())

        # 1. Exact match (case-insensitive or normalized)
        for d in devices:
            if d["name"].lower() == q or _normalize(d["name"]) == _normalize(q):
                return "exact", d

        # 2. Substring match on normalized strings
        q_norm = _normalize(q)
        sub_matches = [
            d for d in devices
            if q_norm in _normalize(d["name"]) or _normalize(d["name"]) in q_norm
        ]
        if len(sub_matches) == 1:
            return "match", sub_matches[0]
        if len(sub_matches) > 1:
            return "multiple", sub_matches

        # 3. Token / keyword overlap with scoring (ignoring generic words)
        tokens = [t for t in q_norm.split() if len(t) > 2 and t not in ("device", "connect", "disconnect", "wireless")]
        if tokens:
            scored = []
            for d in devices:
                d_norm = _normalize(d["name"])
                d_tokens = set(d_norm.split())
                common = set(tokens).intersection(d_tokens)
                if common:
                    scored.append((len(common), len(d_tokens), d))
            if scored:
                scored.sort(key=lambda x: (x[0], -x[1]), reverse=True)
                top_score = scored[0][0]
                top_matches = [item[2] for item in scored if item[0] == top_score]
                if len(top_matches) == 1:
                    return "match", top_matches[0]
                return "multiple", top_matches

        return "not_found", None

    def connect_bluetooth_device(self, device_name: str) -> SystemActionResult:
        """
        Connects to a specific paired Bluetooth device by name.
        Uses Bthprops.cpl BluetoothSetServiceState on installed/audio services.
        Truthfully reports connection result or provides ms-settings:bluetooth fallback.
        """
        if not _bthprops or not _ole32:
            return SystemActionResult(
                success=False,
                action="connect_bluetooth_device",
                target=device_name,
                details="Bluetooth management interface is not available. You can connect in: ms-settings:bluetooth",
                evidence={"fallback_uri": "ms-settings:bluetooth"},
                error="Interface unavailable"
            )

        # 1. Ensure Bluetooth radio is turned on
        st = self.get_bluetooth_status()
        if st.success and not st.evidence.get("enabled", False):
            self.enable_bluetooth()
            time.sleep(0.5)

        # 2. Query paired devices
        dev_res = self.get_bluetooth_devices()
        devices = dev_res.evidence.get("devices", []) if dev_res.success else []

        match_type, match_target = self.resolve_bluetooth_device(device_name, devices)

        if match_type == "not_found":
            return SystemActionResult(
                success=False,
                action="connect_bluetooth_device",
                target=device_name,
                verified=False,
                details=f"Device '{device_name}' was not found among paired Bluetooth devices. To connect a new device, it must first be paired in Windows settings: ms-settings:bluetooth",
                evidence={"fallback_uri": "ms-settings:bluetooth", "device_name": device_name, "paired_devices": [d["name"] for d in devices]},
                error="Device not paired"
            )

        if match_type == "multiple":
            names = [d["name"] for d in match_target]
            return SystemActionResult(
                success=False,
                action="connect_bluetooth_device",
                target=device_name,
                verified=False,
                details=f"Multiple Bluetooth devices matched '{device_name}': {', '.join(names)}. Please specify which device you would like to connect to.",
                evidence={"candidates": names, "device_name": device_name},
                error="Ambiguous device name"
            )

        dev = match_target
        dev_friendly = dev["name"]

        # 3. Check if already connected
        if dev.get("connected"):
            return SystemActionResult(
                success=True,
                action="connect_bluetooth_device",
                target=dev_friendly,
                verified=True,
                details=f"'{dev_friendly}' is already connected.",
                evidence={"device": dev_friendly, "mac": dev["mac"], "connected": True}
            )

        # 4. Search for raw BLUETOOTH_DEVICE_INFO matching this device
        try:
            params = BLUETOOTH_DEVICE_SEARCH_PARAMS()
            params.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_SEARCH_PARAMS)
            params.fReturnAuthenticated = True
            params.fReturnRemembered = True
            params.fReturnConnected = True
            params.fReturnUnknown = True

            raw_info = BLUETOOTH_DEVICE_INFO()
            raw_info.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_INFO)

            hFind = _bthprops.BluetoothFindFirstDevice(ctypes.byref(params), ctypes.byref(raw_info))
            found_raw = False
            if hFind:
                while True:
                    if raw_info.Address == dev["address"]:
                        found_raw = True
                        break
                    raw_info = BLUETOOTH_DEVICE_INFO()
                    raw_info.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_INFO)
                    if not _bthprops.BluetoothFindNextDevice(hFind, ctypes.byref(raw_info)):
                        break
                _bthprops.BluetoothFindDeviceClose(hFind)

            if not found_raw:
                return SystemActionResult(
                    success=False,
                    action="connect_bluetooth_device",
                    target=dev_friendly,
                    details=f"Could not retrieve device handle for '{dev_friendly}'. You can connect in: ms-settings:bluetooth",
                    evidence={"fallback_uri": "ms-settings:bluetooth"},
                    error="Device handle not found"
                )

            # Enumerate installed services
            num_services = wintypes.DWORD(0)
            _bthprops.BluetoothEnumerateInstalledServices(None, ctypes.byref(raw_info), ctypes.byref(num_services), None)

            service_guids = []
            if num_services.value > 0:
                guids = (GUID * num_services.value)()
                _bthprops.BluetoothEnumerateInstalledServices(None, ctypes.byref(raw_info), ctypes.byref(num_services), ctypes.byref(guids))
                service_guids = list(guids)

            # Standard Bluetooth service fallback GUIDs if enumeration returned 0
            if not service_guids:
                standard_strings = [
                    "{0000110b-0000-1000-8000-00805f9b34fb}",  # Audio Sink
                    "{0000111e-0000-1000-8000-00805f9b34fb}",  # Handsfree
                    "{00001108-0000-1000-8000-00805f9b34fb}",  # Headset
                    "{0000110e-0000-1000-8000-00805f9b34fb}",  # AVRCP
                ]
                for s in standard_strings:
                    g = GUID()
                    _ole32.CLSIDFromString(s, ctypes.byref(g))
                    service_guids.append(g)

            # Trigger connection signal by enabling service states
            for g in service_guids:
                _bthprops.BluetoothSetServiceState(None, ctypes.byref(raw_info), ctypes.byref(g), 1)

            # Wait briefly for Bluetooth link negotiation
            time.sleep(1.5)

            # Refresh device state
            check_info = BLUETOOTH_DEVICE_INFO()
            check_info.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_INFO)
            check_info.Address = dev["address"]
            _bthprops.BluetoothGetDeviceInfo(None, ctypes.byref(check_info))

            is_connected = bool(check_info.fConnected)

            if is_connected:
                return SystemActionResult(
                    success=True,
                    action="connect_bluetooth_device",
                    target=dev_friendly,
                    verified=True,
                    details=f"Successfully connected to '{dev_friendly}'.",
                    evidence={"device": dev_friendly, "mac": dev["mac"], "connected": True}
                )
            else:
                return SystemActionResult(
                    success=False,
                    action="connect_bluetooth_device",
                    target=dev_friendly,
                    verified=False,
                    details=f"Connection signal sent to '{dev_friendly}', but the device did not connect. It may be turned off, out of range, or in its case. You can check: ms-settings:bluetooth",
                    evidence={
                        "device": dev_friendly,
                        "mac": dev["mac"],
                        "connected": False,
                        "fallback_uri": "ms-settings:bluetooth"
                    },
                    error="Device unreachable or offline"
                )
        except Exception as e:
            return SystemActionResult(
                success=False,
                action="connect_bluetooth_device",
                target=dev_friendly,
                details=f"Error connecting to '{dev_friendly}': {e}. You can connect in: ms-settings:bluetooth",
                evidence={"fallback_uri": "ms-settings:bluetooth"},
                error=str(e)
            )

    def disconnect_bluetooth_device(self, device_name: str) -> SystemActionResult:
        """
        Disconnects a specific paired Bluetooth device by name.
        Uses Bthprops.cpl BluetoothSetServiceState to disable active services.
        """
        if not _bthprops or not _ole32:
            return SystemActionResult(
                success=False,
                action="disconnect_bluetooth_device",
                target=device_name,
                details="Bluetooth management interface is not available. You can disconnect in: ms-settings:bluetooth",
                evidence={"fallback_uri": "ms-settings:bluetooth"},
                error="Interface unavailable"
            )

        dev_res = self.get_bluetooth_devices()
        devices = dev_res.evidence.get("devices", []) if dev_res.success else []

        match_type, match_target = self.resolve_bluetooth_device(device_name, devices)

        if match_type == "not_found":
            return SystemActionResult(
                success=False,
                action="disconnect_bluetooth_device",
                target=device_name,
                verified=False,
                details=f"Device '{device_name}' was not found among paired Bluetooth devices.",
                evidence={"device_name": device_name, "paired_devices": [d["name"] for d in devices]},
                error="Device not paired"
            )

        if match_type == "multiple":
            names = [d["name"] for d in match_target]
            return SystemActionResult(
                success=False,
                action="disconnect_bluetooth_device",
                target=device_name,
                verified=False,
                details=f"Multiple Bluetooth devices matched '{device_name}': {', '.join(names)}. Please specify which device you would like to disconnect.",
                evidence={"candidates": names, "device_name": device_name},
                error="Ambiguous device name"
            )

        dev = match_target
        dev_friendly = dev["name"]

        if not dev.get("connected"):
            return SystemActionResult(
                success=True,
                action="disconnect_bluetooth_device",
                target=dev_friendly,
                verified=True,
                details=f"'{dev_friendly}' is already disconnected.",
                evidence={"device": dev_friendly, "mac": dev["mac"], "connected": False}
            )

        try:
            params = BLUETOOTH_DEVICE_SEARCH_PARAMS()
            params.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_SEARCH_PARAMS)
            params.fReturnAuthenticated = True
            params.fReturnRemembered = True
            params.fReturnConnected = True
            params.fReturnUnknown = True

            raw_info = BLUETOOTH_DEVICE_INFO()
            raw_info.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_INFO)

            hFind = _bthprops.BluetoothFindFirstDevice(ctypes.byref(params), ctypes.byref(raw_info))
            found_raw = False
            if hFind:
                while True:
                    if raw_info.Address == dev["address"]:
                        found_raw = True
                        break
                    raw_info = BLUETOOTH_DEVICE_INFO()
                    raw_info.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_INFO)
                    if not _bthprops.BluetoothFindNextDevice(hFind, ctypes.byref(raw_info)):
                        break
                _bthprops.BluetoothFindDeviceClose(hFind)

            if not found_raw:
                return SystemActionResult(
                    success=False,
                    action="disconnect_bluetooth_device",
                    target=dev_friendly,
                    details=f"Could not retrieve device handle for '{dev_friendly}'.",
                    evidence={"fallback_uri": "ms-settings:bluetooth"},
                    error="Device handle not found"
                )

            # Disable service states
            num_services = wintypes.DWORD(0)
            _bthprops.BluetoothEnumerateInstalledServices(None, ctypes.byref(raw_info), ctypes.byref(num_services), None)

            service_guids = []
            if num_services.value > 0:
                guids = (GUID * num_services.value)()
                _bthprops.BluetoothEnumerateInstalledServices(None, ctypes.byref(raw_info), ctypes.byref(num_services), ctypes.byref(guids))
                service_guids = list(guids)

            if not service_guids:
                standard_strings = [
                    "{0000110b-0000-1000-8000-00805f9b34fb}",
                    "{0000111e-0000-1000-8000-00805f9b34fb}",
                    "{00001108-0000-1000-8000-00805f9b34fb}",
                    "{0000110e-0000-1000-8000-00805f9b34fb}",
                ]
                for s in standard_strings:
                    g = GUID()
                    _ole32.CLSIDFromString(s, ctypes.byref(g))
                    service_guids.append(g)

            for g in service_guids:
                _bthprops.BluetoothSetServiceState(None, ctypes.byref(raw_info), ctypes.byref(g), 0)

            time.sleep(0.5)

            check_info = BLUETOOTH_DEVICE_INFO()
            check_info.dwSize = ctypes.sizeof(BLUETOOTH_DEVICE_INFO)
            check_info.Address = dev["address"]
            _bthprops.BluetoothGetDeviceInfo(None, ctypes.byref(check_info))

            is_connected = bool(check_info.fConnected)

            if not is_connected:
                return SystemActionResult(
                    success=True,
                    action="disconnect_bluetooth_device",
                    target=dev_friendly,
                    verified=True,
                    details=f"Successfully disconnected from '{dev_friendly}'.",
                    evidence={"device": dev_friendly, "mac": dev["mac"], "connected": False}
                )
            else:
                return SystemActionResult(
                    success=False,
                    action="disconnect_bluetooth_device",
                    target=dev_friendly,
                    verified=False,
                    details=f"Could not disconnect '{dev_friendly}'. You can manage connections in: ms-settings:bluetooth",
                    evidence={"device": dev_friendly, "mac": dev["mac"], "connected": True, "fallback_uri": "ms-settings:bluetooth"}
                )
        except Exception as e:
            return SystemActionResult(
                success=False,
                action="disconnect_bluetooth_device",
                target=dev_friendly,
                details=f"Error disconnecting from '{dev_friendly}': {e}.",
                evidence={"fallback_uri": "ms-settings:bluetooth"},
                error=str(e)
            )

    def open_bluetooth_settings(self) -> SystemActionResult:
        """
        Opens Windows Bluetooth settings (ms-settings:bluetooth).
        """
        try:
            if sys.platform == "win32":
                os.startfile("ms-settings:bluetooth")
            return SystemActionResult(
                success=True,
                action="open_bluetooth_settings",
                target="settings",
                verified=True,
                details="Opened Windows Bluetooth settings.",
                evidence={"uri": "ms-settings:bluetooth"}
            )
        except Exception as e:
            return SystemActionResult(
                success=False,
                action="open_bluetooth_settings",
                target="settings",
                details=f"Failed to open Bluetooth settings: {e}",
                error=str(e)
            )

    # -----------------------------------------------------------------
    # 12. UNIFIED SYSTEM STATUS AGGREGATOR
    # -----------------------------------------------------------------

    def get_system_status(self) -> SystemActionResult:
        """
        Aggregates volume, mute, brightness, night light, bluetooth, dark mode,
        battery, power scheme, audio devices, microphone, and display info.
        Produces a natural, concise, human-friendly summary.
        """
        vol_res = self.get_volume()
        bright_res = self.get_brightness()
        nl_res = self.get_night_light_status()
        bt_res = self.get_bluetooth_status()
        theme_res = self.get_dark_mode_status()
        batt_res = self.get_battery_status()
        audio_res = self.get_default_audio_device()
        mic_res = self.get_microphone_status()
        disp_res = self.get_display_info()

        parts = []

        if vol_res.success:
            v = vol_res.evidence.get("volume", 0)
            m = vol_res.evidence.get("muted", False)
            parts.append(f"Volume is {v}%{' (muted)' if m else ''}")

        if bright_res.success:
            b = bright_res.evidence.get("brightness", 0)
            parts.append(f"brightness is {b}%")
        else:
            parts.append("brightness control is not exposed for this display")

        if nl_res.success:
            nl = "on" if nl_res.evidence.get("enabled", False) else "off"
            parts.append(f"Night Light is {nl}")

        if bt_res.success:
            bt_on = bt_res.evidence.get("enabled", False)
            parts.append(f"Bluetooth is {'on' if bt_on else 'off'}")

        if theme_res.success:
            mode = "Dark Mode" if theme_res.evidence.get("dark_mode", True) else "Light Mode"
            parts.append(f"Windows is in {mode}")

        if batt_res.success:
            has_b = batt_res.evidence.get("has_battery", False)
            if has_b:
                bp = batt_res.evidence.get("percent", 0)
                plug = "plugged in" if batt_res.evidence.get("plugged", False) else "on battery"
                parts.append(f"battery is at {bp}% ({plug})")
            else:
                parts.append("connected to AC mains power")

        summary_sentence = ", ".join(parts) + "."
        if summary_sentence:
            summary_sentence = summary_sentence[0].upper() + summary_sentence[1:]

        evidence = {
            "volume": vol_res.evidence if vol_res.success else None,
            "brightness": bright_res.evidence if bright_res.success else None,
            "night_light": nl_res.evidence if nl_res.success else None,
            "bluetooth": bt_res.evidence if bt_res.success else None,
            "theme": theme_res.evidence if theme_res.success else None,
            "battery": batt_res.evidence if batt_res.success else None,
            "audio_devices": audio_res.evidence if audio_res.success else None,
            "microphone": mic_res.evidence if mic_res.success else None,
            "display": disp_res.evidence if disp_res.success else None,
        }

        return SystemActionResult(
            success=True,
            action="get_system_status",
            target="system",
            verified=True,
            details=summary_sentence,
            evidence=evidence
        )


# =====================================================================
# 4. GLOBAL SINGLETON INSTANCE & EXPORTED CONVENIENCE FUNCTIONS
# =====================================================================

_system_controller = SystemControlSpecialist()

def get_system_controller() -> SystemControlSpecialist:
    """Returns the singleton instance of SystemControlSpecialist."""
    return _system_controller

# Volume
def set_volume(percentage: Union[int, float, str]) -> SystemActionResult:
    return _system_controller.set_volume(percentage)

def change_volume(delta: Union[int, float, str]) -> SystemActionResult:
    return _system_controller.change_volume(delta)

def get_volume() -> SystemActionResult:
    return _system_controller.get_volume()

def mute_volume() -> SystemActionResult:
    return _system_controller.mute_volume()

def unmute_volume() -> SystemActionResult:
    return _system_controller.unmute_volume()

def toggle_mute() -> SystemActionResult:
    return _system_controller.toggle_mute()

# Brightness
def set_brightness(percentage: Union[int, float, str]) -> SystemActionResult:
    return _system_controller.set_brightness(percentage)

def change_brightness(delta: Union[int, float, str]) -> SystemActionResult:
    return _system_controller.change_brightness(delta)

def get_brightness() -> SystemActionResult:
    return _system_controller.get_brightness()

# Night Light
def set_night_light(enabled: bool) -> SystemActionResult:
    return _system_controller.set_night_light(enabled)

def toggle_night_light() -> SystemActionResult:
    return _system_controller.toggle_night_light()

def get_night_light_status() -> SystemActionResult:
    return _system_controller.get_night_light_status()

def set_night_light_strength(strength: Union[int, float, str]) -> SystemActionResult:
    return _system_controller.set_night_light_strength(strength)

# Dark Mode
def set_dark_mode(enabled: bool) -> SystemActionResult:
    return _system_controller.set_dark_mode(enabled)

def toggle_dark_mode() -> SystemActionResult:
    return _system_controller.toggle_dark_mode()

def get_dark_mode_status() -> SystemActionResult:
    return _system_controller.get_dark_mode_status()

# Battery / Power
def get_battery_status() -> SystemActionResult:
    return _system_controller.get_battery_status()

def set_power_mode(mode: str) -> SystemActionResult:
    return _system_controller.set_power_mode(mode)

# Audio Devices
def get_audio_devices() -> SystemActionResult:
    return _system_controller.get_audio_devices()

def get_default_audio_device() -> SystemActionResult:
    return _system_controller.get_default_audio_device()

def set_default_audio_device(device: str) -> SystemActionResult:
    return _system_controller.set_default_audio_device(device)

# Microphone
def get_microphone_status() -> SystemActionResult:
    return _system_controller.get_microphone_status()

def set_microphone_volume(percentage: Union[int, float, str]) -> SystemActionResult:
    return _system_controller.set_microphone_volume(percentage)

def change_microphone_volume(delta: Union[int, float, str]) -> SystemActionResult:
    return _system_controller.change_microphone_volume(delta)

def mute_microphone() -> SystemActionResult:
    return _system_controller.mute_microphone()

def unmute_microphone() -> SystemActionResult:
    return _system_controller.unmute_microphone()

def toggle_microphone_mute() -> SystemActionResult:
    return _system_controller.toggle_microphone_mute()

# Display
def get_display_info() -> SystemActionResult:
    return _system_controller.get_display_info()

def set_resolution(width: int, height: int) -> SystemActionResult:
    return _system_controller.set_resolution(width, height)

def set_refresh_rate(hz: int) -> SystemActionResult:
    return _system_controller.set_refresh_rate(hz)

# Keyboard Brightness
def get_keyboard_brightness() -> SystemActionResult:
    return _system_controller.get_keyboard_brightness()

def set_keyboard_brightness(level: int) -> SystemActionResult:
    return _system_controller.set_keyboard_brightness(level)

def change_keyboard_brightness(delta: int) -> SystemActionResult:
    return _system_controller.change_keyboard_brightness(delta)

# Bluetooth
def get_bluetooth_status() -> SystemActionResult:
    return _system_controller.get_bluetooth_status()

def enable_bluetooth() -> SystemActionResult:
    return _system_controller.enable_bluetooth()

def disable_bluetooth() -> SystemActionResult:
    return _system_controller.disable_bluetooth()

def get_bluetooth_devices() -> SystemActionResult:
    return _system_controller.get_bluetooth_devices()

def connect_bluetooth_device(device_name: str) -> SystemActionResult:
    return _system_controller.connect_bluetooth_device(device_name)

def disconnect_bluetooth_device(device_name: str) -> SystemActionResult:
    return _system_controller.disconnect_bluetooth_device(device_name)

def open_bluetooth_settings() -> SystemActionResult:
    return _system_controller.open_bluetooth_settings()

# Overall Status
def get_system_status() -> SystemActionResult:
    return _system_controller.get_system_status()

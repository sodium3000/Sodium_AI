"""
manage_autostart.py — Enable, disable, or check Windows auto-start for SODIUM AI.

Usage:
    python manage_autostart.py enable
    python manage_autostart.py disable
    python manage_autostart.py status
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parent
MAIN_PY     = PROJECT_DIR / "main.py"
STARTUP_DIR = Path(os.environ.get("APPDATA", "")) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
SHORTCUT    = STARTUP_DIR / "SODIUM_AI.lnk"


def _get_pythonw() -> str:
    py = Path(sys.executable)
    pw = py.with_name("pythonw.exe")
    return str(pw if pw.exists() else py)


def enable_autostart() -> str:
    pythonw = _get_pythonw()
    STARTUP_DIR.mkdir(parents=True, exist_ok=True)
    ps_script = (
        "$WshShell = New-Object -ComObject WScript.Shell; "
        f"$Shortcut = $WshShell.CreateShortcut('{SHORTCUT}'); "
        f"$Shortcut.TargetPath = '{pythonw}'; "
        f"$Shortcut.Arguments = '\"{MAIN_PY}\"'; "
        f"$Shortcut.WorkingDirectory = '{PROJECT_DIR}'; "
        "$Shortcut.Description = 'Launch SODIUM AI on Windows Startup'; "
        "$Shortcut.Save()"
    )
    res = subprocess.run(
        ["powershell", "-NoProfile", "-Command", ps_script],
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "Failed to create startup shortcut.")
    return f"Auto-start ENABLED: {SHORTCUT}"


def disable_autostart() -> str:
    if SHORTCUT.exists():
        SHORTCUT.unlink()
        return f"Auto-start DISABLED (removed {SHORTCUT})."
    return "Auto-start is already disabled."


def status_autostart() -> str:
    if SHORTCUT.exists():
        return f"Auto-start is ENABLED ({SHORTCUT})."
    return "Auto-start is DISABLED."


if __name__ == "__main__":
    cmd = (sys.argv[1] if len(sys.argv) > 1 else "status").strip().lower()
    if cmd == "enable":
        print(enable_autostart())
    elif cmd == "disable":
        print(disable_autostart())
    else:
        print(status_autostart())

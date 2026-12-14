"""Windows system layer for SleepGuard: network, CPU, processes, idle time, and power actions."""

from __future__ import annotations

import ctypes
from pathlib import Path
import subprocess
import sys
import time
from typing import Any

import psutil

from .core import PowerAction

_NOISY_PROCESSES = {
    "system idle process",
    "system",
    "registry",
    "memory compression",
    "smss.exe",
    "csrss.exe",
    "wininit.exe",
    "services.exe",
    "lsass.exe",
    "svchost.exe",
    "fontdrvhost.exe",
    "conhost.exe",
    "dwm.exe",
    "sihost.exe",
    "taskhostw.exe",
    "runtimebroker.exe",
    "ctfmon.exe",
    "audiodg.exe",
    "wudfhost.exe",
    "dashost.exe",
    "dllhost.exe",
    "searchindexer.exe",
    "securityhealthservice.exe",
}


class _LastInputInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint),
        ("dwTime", ctypes.c_uint),
    ]


class SystemMonitor:
    """Collects live Windows system metrics via psutil and Win32 APIs."""

    def __init__(self) -> None:
        self._last_net_bytes_recv: int | None = None
        self._last_net_time: float | None = None
        try:
            net = psutil.net_io_counters()
            if net is not None:
                self._last_net_bytes_recv = int(net.bytes_recv)
                self._last_net_time = time.monotonic()
        except Exception:
            pass

        try:
            psutil.cpu_percent(interval=None)
        except Exception:
            pass

    def get_download_kbps(self) -> float | None:
        """Returns current download speed in KB/s, or None on the initial baseline tick."""
        try:
            net = psutil.net_io_counters()
            if net is None:
                return None
            now = time.monotonic()
            current_bytes = int(net.bytes_recv)
            if self._last_net_bytes_recv is None or self._last_net_time is None:
                self._last_net_bytes_recv = current_bytes
                self._last_net_time = now
                return None

            dt = now - self._last_net_time
            if dt <= 0.05:
                return None

            delta = max(0, current_bytes - self._last_net_bytes_recv)
            self._last_net_bytes_recv = current_bytes
            self._last_net_time = now
            return (delta / dt) / 1024.0
        except Exception:
            return None

    def get_cpu_percent(self) -> float:
        """Returns overall CPU utilization percentage."""
        try:
            return float(psutil.cpu_percent(interval=None))
        except Exception:
            return 0.0

    def get_running_process_names(self) -> set[str]:
        """Returns a lowercase set of all currently running process names."""
        names: set[str] = set()
        try:
            for proc in psutil.process_iter(["name"]):
                name = proc.info.get("name")
                if name:
                    names.add(str(name).strip().lower())
        except Exception:
            pass
        return names

    def list_user_processes(self) -> list[str]:
        """Returns a sorted list of user-facing processes with core OS noise filtered out."""
        seen_lower: dict[str, str] = {}
        try:
            for proc in psutil.process_iter(["name"]):
                raw_name = proc.info.get("name")
                if not raw_name:
                    continue
                name = str(raw_name).strip()
                lower = name.lower()
                if lower in _NOISY_PROCESSES:
                    continue
                if lower not in seen_lower:
                    seen_lower[lower] = name
        except Exception:
            pass
        return sorted(seen_lower.values(), key=str.lower)

    def get_idle_seconds(self) -> float:
        """Returns user mouse/keyboard idle time in seconds."""
        try:
            user32 = ctypes.windll.user32
            lii = _LastInputInfo()
            lii.cbSize = ctypes.sizeof(_LastInputInfo)
            if not user32.GetLastInputInfo(ctypes.byref(lii)):
                return 0.0
            tick = user32.GetTickCount()
            elapsed_ms = (tick - lii.dwTime) & 0xFFFFFFFF
            return elapsed_ms / 1000.0
        except Exception:
            return 0.0


def get_asset_path(filename: str) -> Path:
    """Resolves an asset path both from source and inside a PyInstaller bundle."""
    base_dir = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base_dir / "assets" / filename


def set_windows_app_user_model_id(app_id: str = "SleepGuard.App.1") -> None:
    """Sets Windows AppUserModelID so the taskbar uses SleepGuard's own icon."""
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(app_id)
    except Exception:
        pass


def apply_window_icon(window: Any) -> None:
    """Applies SleepGuard's custom icon to a tkinter window and Windows taskbar."""
    try:
        import tkinter as tk

        png_path = get_asset_path("sleepguard.png")
        if png_path.is_file():
            photo = tk.PhotoImage(file=str(png_path))
            window._icon_photo = photo  # Keep reference to prevent GC
            window.iconphoto(True, photo)
    except Exception:
        pass

    try:
        ico_path = get_asset_path("sleepguard.ico")
        if ico_path.is_file():
            window.iconbitmap(str(ico_path))
    except Exception:
        pass


def enable_dpi_awareness() -> None:
    """Enables crisp high-DPI text rendering on Windows."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def apply_windows_dark_titlebar(window: Any) -> None:
    """Applies dark titlebar styling on Windows 10/11 when supported."""
    try:
        window.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(window.winfo_id())
        if not hwnd:
            hwnd = window.winfo_id()
        value = ctypes.c_int(1)
        for attr in (20, 19):
            res = ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd,
                attr,
                ctypes.byref(value),
                ctypes.sizeof(value),
            )
            if res == 0:
                break
    except Exception:
        pass


def perform_power_action(action: PowerAction) -> str:
    """Executes the actual Windows power action."""
    creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    if action is PowerAction.SHUTDOWN:
        subprocess.run(
            ["shutdown", "/s", "/t", "0"],
            check=False,
            creationflags=creation_flags,
        )
        return "Shutting down PC"

    if action is PowerAction.HIBERNATE:
        subprocess.run(
            ["shutdown", "/h"],
            check=False,
            creationflags=creation_flags,
        )
        return "Hibernating PC"

    if action is PowerAction.SLEEP:
        ctypes.windll.powrprof.SetSuspendState(False, False, False)
        return "Putting PC to sleep"

    if action is PowerAction.LOCK:
        ctypes.windll.user32.LockWorkStation()
        return "Screen locked"

    raise ValueError(f"Unknown action: {action}")

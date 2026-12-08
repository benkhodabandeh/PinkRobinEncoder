# bootstrap.py
"""
Process-level startup configuration.

Windows fixes a process's DPI awareness once, when the first window is created.
CustomTkinter asks for per-monitor-v1 when it is imported, which leaves the
non-client area blurry on mixed-DPI desktops, so this module claims
per-monitor-v2 first. Import it before any GUI module.
"""

from __future__ import annotations

import logging
import platform

logger = logging.getLogger(__name__)

# DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 pseudo-handle.
_PER_MONITOR_V2 = -4


def _user32():
    """user32 with DPI-entry signatures set, so pseudo-handles survive ctypes."""
    from ctypes import c_bool, c_int, c_void_p, windll

    user32 = windll.user32
    user32.SetProcessDpiAwarenessContext.argtypes = [c_void_p]
    user32.SetProcessDpiAwarenessContext.restype = c_bool
    user32.GetThreadDpiAwarenessContext.argtypes = []
    user32.GetThreadDpiAwarenessContext.restype = c_void_p
    user32.AreDpiAwarenessContextsEqual.argtypes = [c_void_p, c_void_p]
    user32.AreDpiAwarenessContextsEqual.restype = c_bool
    user32.GetAwarenessFromDpiAwarenessContext.argtypes = [c_void_p]
    user32.GetAwarenessFromDpiAwarenessContext.restype = c_int
    return user32


def _current_awareness() -> str | None:
    """Report the awareness the process actually has, if it can be read."""
    if platform.system() != "Windows":
        return None
    try:
        from ctypes import c_void_p

        user32 = _user32()
        context = user32.GetThreadDpiAwarenessContext()
        if user32.AreDpiAwarenessContextsEqual(context, c_void_p(_PER_MONITOR_V2)):
            return "per-monitor-v2"
        level = user32.GetAwarenessFromDpiAwarenessContext(context)
        return {0: "unaware", 1: "system", 2: "per-monitor"}.get(level, "unknown")
    except Exception:
        logger.debug("Could not read the process DPI awareness.", exc_info=True)
    return None


def enable_high_dpi() -> None:
    """Opt into per-monitor-v2 DPI awareness where the OS supports it."""
    if platform.system() != "Windows":
        return
    if _current_awareness() == "per-monitor-v2":
        logger.debug("Process already runs per-monitor-v2 DPI awareness.")
        return
    try:
        from ctypes import c_void_p

        if _user32().SetProcessDpiAwarenessContext(c_void_p(_PER_MONITOR_V2)):
            logger.debug("Per-monitor v2 DPI awareness enabled.")
            return
    except Exception:
        logger.debug("Per-monitor v2 DPI awareness is unavailable.")

    try:
        from ctypes import windll

        windll.shcore.SetProcessDpiAwareness(2)
        logger.debug("Fell back to per-monitor DPI awareness.")
    except Exception:
        logger.debug("System DPI awareness left at the platform default.")


def describe_display() -> str:
    """Short, log-friendly description of the display configuration."""
    scale = 1.0
    if platform.system() == "Windows":
        try:
            from ctypes import windll

            scale = windll.shcore.GetScaleFactorForDevice(0) / 100.0
        except Exception:
            logger.debug("Could not read the system DPI scale.")
    awareness = _current_awareness() or "platform-default"
    return f"dpi-awareness={awareness} system-scale={scale:.2f}"


enable_high_dpi()

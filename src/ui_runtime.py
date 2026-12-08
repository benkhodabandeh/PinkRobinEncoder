# ui_runtime.py
"""
Window-level polish and frame pacing helpers.

Tk redraws on its own schedule, so the only thing the application controls is
how much work it hands the event loop per frame. The helpers here keep that
work small and predictable: a time-budgeted queue drain, coalesced recomputes,
and one-time Windows window decoration.
"""

from __future__ import annotations

import logging
import platform
import queue
import time
from collections.abc import Callable
from typing import Any

import customtkinter as ctk

import config

logger = logging.getLogger(__name__)

# Frame pacing: a 16 ms tick while work is queued keeps the UI at display
# refresh rate; the idle tick is slower so an idle window costs almost nothing.
TICK_ACTIVE_MS = 16
TICK_IDLE_MS = 40
FRAME_BUDGET_MS = 6.0


def frame_delay(queue_depth: int) -> int:
    """Milliseconds until the next UI queue drain."""
    return TICK_ACTIVE_MS if queue_depth > 0 else TICK_IDLE_MS


class Coalescer:
    """Collapse a burst of identical requests into one call on the next frame.

    Slider drags, typing and window resizes all fire many events per frame.
    Recomputing on every event is what makes a Tk interface feel heavy; this
    runs the work once, after the burst settles.
    """

    def __init__(self, widget: Any) -> None:
        self._widget = widget
        self._pending: dict[str, str] = {}
        self._callbacks: dict[str, Callable[[], None]] = {}

    def request(self, key: str, callback: Callable[[], None], delay_ms: int = 0) -> None:
        self._callbacks[key] = callback
        if key in self._pending:
            return
        try:
            self._pending[key] = self._widget.after(delay_ms, lambda k=key: self._run(k))
        except Exception:
            logger.debug("Coalescer could not schedule %r", key)

    def _run(self, key: str) -> None:
        self._pending.pop(key, None)
        callback = self._callbacks.pop(key, None)
        if callback is None:
            return
        try:
            callback()
        except Exception:
            logger.exception("Coalesced UI update %r failed", key)

    def cancel(self, key: str) -> None:
        handle = self._pending.pop(key, None)
        if handle:
            try:
                self._widget.after_cancel(handle)
            except Exception:
                logger.debug("Coalescer cancel raced completion for %r", key)
        self._callbacks.pop(key, None)


def apply_window_polish(window: ctk.CTk) -> None:
    """Title, size, centre and decorate the main window for this display."""
    window.title(f"{config.APP_NAME} {config.APP_VERSION_LABEL}")
    scale = _window_scale(window)
    screen_w, screen_h = window.winfo_screenwidth(), window.winfo_screenheight()
    width = min(int(1440 * scale), int(screen_w * 0.92))
    height = min(int(900 * scale), int(screen_h * 0.90))
    x = max(0, (screen_w - width) // 2)
    y = max(0, (screen_h - height) // 3)
    window.geometry(f"{width}x{height}+{x}+{y}")
    window.minsize(int(1080 * scale), int(720 * scale))
    _enable_dark_title_bar(window)


def _window_scale(window: Any) -> float:
    try:
        return float(window._get_window_scaling())
    except Exception:
        return 1.0


def _enable_dark_title_bar(window: Any) -> None:
    """Ask DWM to draw the title bar dark, matching the app surface."""
    if platform.system() != "Windows":
        return
    try:
        from ctypes import byref, c_int, windll

        window.update_idletasks()
        hwnd = windll.user32.GetParent(window.winfo_id())
        enabled = c_int(1)
        for attribute in (20, 19):  # DWMWA_USE_IMMERSIVE_DARK_MODE, pre-20H1 value
            if windll.dwmapi.DwmSetWindowAttribute(
                hwnd, attribute, byref(enabled), 4
            ) == 0:
                break
    except Exception:
        logger.debug("Dark title bar is unavailable on this system.")


def _fade_in(window: Any, alpha: float) -> None:
    """Ease a toast in instead of snapping it onto the screen."""
    if not window.winfo_exists():
        return
    alpha = min(0.97, alpha + 0.16)
    try:
        window.attributes("-alpha", alpha)
    except Exception:
        return
    if alpha < 0.97:
        window.after(16, lambda: _fade_in(window, alpha))


def _dismiss_toast(window: Any) -> None:
    if not window.winfo_exists():
        return
    try:
        alpha = float(window.attributes("-alpha"))
    except Exception:
        window.destroy()
        return
    if alpha <= 0.08:
        window.destroy()
        return
    try:
        window.attributes("-alpha", max(0.0, alpha - 0.14))
    except Exception:
        window.destroy()
        return
    window.after(16, lambda: _dismiss_toast(window))


def show_toast(app: Any, title: str, message: str, duration_ms: int = 2600) -> None:
    """Non-blocking confirmation used for routine successes."""
    previous = getattr(app, "_active_toast", None)
    if previous is not None:
        try:
            if previous.winfo_exists():
                previous.destroy()
        except Exception:
            logger.debug("Previous toast was already gone.")

    try:
        toast = ctk.CTkToplevel(app)
        toast.overrideredirect(True)
        toast.attributes("-topmost", True)
        toast.configure(fg_color=config.Theme.BACKGROUND)
        card = ctk.CTkFrame(
            toast,
            fg_color=config.Theme.SURFACE,
            corner_radius=config.Theme.CORNER_RADIUS + 4,
            border_width=1,
            border_color=config.Theme.BORDER,
        )
        card.pack(fill="both", expand=True, padx=1, pady=1)
        ctk.CTkLabel(
            card,
            text=title,
            font=(config.Theme.FONT_FAMILY, 12, "bold"),
            text_color=config.Theme.TEXT_PRIMARY,
        ).pack(anchor="w", padx=14, pady=(10, 0))
        ctk.CTkLabel(
            card,
            text=message,
            font=(config.Theme.FONT_FAMILY, 11),
            text_color=config.Theme.TEXT_SECONDARY,
            wraplength=340,
            justify="left",
        ).pack(anchor="w", padx=14, pady=(3, 10))

        app.update_idletasks()
        x = app.winfo_rootx() + max(24, app.winfo_width() - 420)
        y = app.winfo_rooty() + max(24, app.winfo_height() - 150)
        toast.geometry(f"400x92+{x}+{y}")
        toast.attributes("-alpha", 0.0)
        _fade_in(toast, 0.0)
        toast.after(duration_ms, lambda: _dismiss_toast(toast))
        app._active_toast = toast
    except Exception:
        logger.info("Toast fallback: %s - %s", title, message)
        app._set_status(f"{title}: {message}")


def drain_queue(app: Any) -> int:
    """Run queued UI callbacks until the frame budget is spent.

    Returns the number of callbacks executed. A time budget rather than a
    fixed count keeps a heavy callback from stalling the window for a whole
    frame, and keeps light frames from being needlessly split.
    """
    started = time.perf_counter()
    executed = 0
    while True:
        try:
            callback = app.ui_update_queue.get_nowait()
        except queue.Empty:
            break
        try:
            if callable(callback):
                callback()
                executed += 1
        except Exception:
            logger.exception("UI callback failed")
        if (time.perf_counter() - started) * 1000 >= FRAME_BUDGET_MS:
            break
    return executed

# app.py
"""
Application shell: window layout, workspace mode, state and the UI event pump.

The window is split into a shared right rail (preview, action bar, queue) and a
left rail that swaps between the guided and advanced workspaces. All heavy work
runs in worker threads; the main thread only renders, and every render is
coalesced into the next frame.
"""

from __future__ import annotations

# Imported ahead of CustomTkinter: it claims per-monitor-v2 DPI awareness,
# and Windows only allows the choice once per process.
import bootstrap

import logging
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import weakref
from collections.abc import Callable
from tkinter import messagebox
from typing import Any

import customtkinter as ctk

import config
import gui_panels
import gui_tasks
import gui_updaters
import logger_setup
import planner
import ui_components
import ui_runtime
import utils
import validators
from gui_support import OperationCancelledError

logger = logging.getLogger(__name__)


class App(ctk.CTk):
    """Main window."""

    def __init__(self) -> None:
        super().__init__()
        self._init_state()
        logger_setup.setup_logging()
        self._validate_configuration()
        self._check_dependencies()
        self._load_assets()
        ui_runtime.apply_window_polish(self)
        self._create_layout()
        self._bind_shortcuts()
        self.set_mode("simple", initial=True)
        self.protocol("WM_DELETE_WINDOW", self.on_closing)
        self._update_ui_state()
        gui_updaters.update_source_slider(self)
        gui_updaters.update_quality_slider(self)
        gui_updaters.update_advanced_speed_slider(self)
        gui_updaters.update_mb_button_display(self)
        self.after(30, self._initialize_async)
        self.after(ui_runtime.TICK_IDLE_MS, self._process_ui_queue)
        logger.info("%s %s started.", config.APP_NAME, config.APP_VERSION_LABEL)

    # --- State -------------------------------------------------------------
    def _init_state(self) -> None:
        self.mode: str = "simple"

        self.input_file_original: str | None = None
        self.input_file_info: dict[str, Any] = {}
        self.destination_path: str | None = None
        self.app_temp_dir: str | None = None
        self.metadata: dict[str, str] = dict.fromkeys(config.METADATA_USER_FIELDS, "")
        self.is_video_loaded = False

        self.selected_standard_presets: set[str] = set()
        self.selected_fast_presets: set[str] = set()
        self.selected_workflow_presets: set[str] = set()

        self.simple_quality_var = ctk.StringVar(
            value=config.QUALITY_INTENTS[config.DEFAULT_QUALITY_INTENT]["label"]
        )
        self.simple_speed_var = ctk.StringVar(
            value=config.SPEED_BUDGETS[config.DEFAULT_SPEED_BUDGET]["label"]
        )
        self.resolution_var = ctk.StringVar(
            value=config.EXPORT_RESOLUTIONS[config.DEFAULT_EXPORT_RESOLUTION]["label"]
        )
        self.target_mode_var = ctk.StringVar(
            value=config.TARGET_MODES[config.DEFAULT_TARGET_MODE]["label"]
        )
        self.codec_var = ctk.StringVar(
            value=config.CODEC_PREFERENCES[config.DEFAULT_CODEC_PREFERENCE]["label"]
        )
        self.advanced_speed_var = ctk.StringVar(value=config.DEFAULT_SPEED_BUDGET)
        self.source_material_var = ctk.StringVar(value=config.DEFAULT_SOURCE_MATERIAL)
        self.quality_level_var = ctk.StringVar(value=config.Quality.DEFAULT_LEVEL)
        self.crop_mode_var = ctk.StringVar(value=config.DEFAULT_CROP_MODE)
        self.custom_crop_var = ctk.StringVar(value="")
        self.is_downmix_enabled = ctk.BooleanVar(value=False)
        self.is_stills_enabled = ctk.BooleanVar(value=True)
        self.target_mb_var = ctk.StringVar(
            value=str(config.WORKFLOW_PRESETS["THE_JOB"]["default_target_mb"])
        )
        self.target_mb_display_var = ctk.StringVar(value="Target Size")

        self.preview_stills_paths: list[str] = []
        self.preview_stills_timestamps: list[float] = []
        self.preview_stills_colors: dict[str, list[str]] = {}
        self.current_preview_index = -1
        self._preview_source: tuple[str, Any] | None = None
        self._preview_composed: tuple[Any, Any] | None = None
        self._preview_photo: Any | None = None
        self._last_preview_key: Any = None
        self._last_preview_size: tuple[int, int] | None = None
        self.logo_photo_image: Any | None = None
        self.icon_path: str | None = None

        self.batch_queue: list[dict[str, Any]] = []
        self.ui_update_queue: queue.Queue = queue.Queue()
        self.coalescer = ui_runtime.Coalescer(self)

        self.is_processing = False
        self.is_preparing = False
        self.cancel_requested = False
        self.process_holder: list[subprocess.Popen] = []
        self.processing_task_description = ""
        self.current_encoding_job_description = ""

        self.app_settings: dict[str, Any] = {}
        self.perf_history: list[dict[str, Any]] = []
        self.qc_window: tk.Toplevel | None = None
        self.widget_refs: dict[str, Any] = {}

        self._progress_mode = "determinate"
        self._progress_visible = False
        self._progress_value = 0.0
        self._progress_target = 0.0
        self._progress_anim_job: str | None = None
        self._progress_token: object | None = None
        self._status_pulse_job: str | None = None
        self._status_pulse_token: object | None = None
        self._preset_styles: dict[str, bool] = {}
        self._state_cache: dict[str, str] = {}
        self._status_text = ""
        self._active_toast: Any | None = None

    # --- Startup -----------------------------------------------------------
    def _validate_configuration(self) -> None:
        try:
            config.validate_presets()
        except ValueError as exc:
            self._fatal("Configuration error", str(exc))

    def _check_dependencies(self) -> None:
        missing = [
            name
            for name, path in (
                (config.FFMPEG_EXE, utils.get_ffmpeg_path()),
                (config.FFPROBE_EXE, utils.get_ffprobe_path()),
            )
            if not path
        ]
        if missing:
            self._fatal(
                "Dependency error",
                f"Cannot find {' and '.join(missing)}.\n\n"
                "Keep the bundled FFmpeg next to the application in a 'bin' folder.",
            )

    def _load_assets(self) -> None:
        logger.info("Display: %s", bootstrap.describe_display())
        self.icon_path = utils.find_resource_path("icon.ico")
        if not self.icon_path:
            logger.warning("Application icon not found.")
        logo_path = utils.find_resource_path(config.LOGO_FILENAME)
        if logo_path and os.path.exists(logo_path):
            try:
                from PIL import Image, ImageTk

                with Image.open(logo_path) as logo:
                    logo.thumbnail((200, 200), Image.Resampling.LANCZOS)
                    self.logo_photo_image = ImageTk.PhotoImage(logo)
            except Exception as exc:
                logger.warning("Could not load the logo: %s", exc)
        if self.icon_path:
            try:
                self.iconbitmap(default=self.icon_path)
            except tk.TclError:
                logger.warning("Could not apply the window icon.")

    def _create_layout(self) -> None:
        padding = config.Theme.PADDING
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(1, weight=1)

        top = ctk.CTkFrame(self, fg_color=config.Theme.BACKGROUND, corner_radius=0)
        top.grid(row=0, column=0, sticky="ew", padx=padding, pady=(padding, 0))
        gui_panels.create_top_bar(self, top)

        body = ctk.CTkFrame(self, fg_color=config.Theme.BACKGROUND, corner_radius=0)
        body.grid(row=1, column=0, sticky="nsew")
        body.grid_columnconfigure(0, weight=0, minsize=config.Theme.LEFT_PANEL_WIDTH)
        body.grid_columnconfigure(1, weight=1)
        body.grid_rowconfigure(0, weight=1)

        left = ctk.CTkFrame(body, fg_color=config.Theme.BACKGROUND, corner_radius=0)
        left.grid(
            row=0, column=0, sticky="nsew", padx=(padding, padding // 2), pady=(padding, 4)
        )
        left.grid_columnconfigure(0, weight=1)
        left.grid_rowconfigure(0, weight=1)
        gui_panels.create_simple_panel(self, left)
        gui_panels.create_advanced_panel(self, left)

        right = ctk.CTkFrame(body, fg_color=config.Theme.BACKGROUND, corner_radius=0)
        right.grid(
            row=0, column=1, sticky="nsew", padx=(padding // 2, padding), pady=(padding, 4)
        )
        right.grid_columnconfigure(0, weight=1)
        # Give the queue a fair share so the preview does not own a tall,
        # mostly-empty letterbox.
        right.grid_rowconfigure(0, weight=3)
        right.grid_rowconfigure(2, weight=2)
        gui_panels.create_preview_panel(self, right)
        gui_panels.create_control_panel(self, right)
        gui_panels.create_queue_panel(self, right)

        status = ctk.CTkFrame(self, fg_color=config.Theme.SURFACE, corner_radius=0, height=30)
        status.grid(row=2, column=0, sticky="ew")
        status.grid_columnconfigure(1, weight=1)
        gui_panels.create_status_bar(self, status)

        # Draw the empty queue once so the panel never reads as a blank box.
        gui_panels.update_queue_display(self)

    def _bind_shortcuts(self) -> None:
        for sequence in ("<Control-o>", "<Control-O>"):
            self.bind(sequence, lambda event: self._load_from_shortcut())
        for sequence in ("<Control-s>", "<Control-S>"):
            self.bind(sequence, lambda event: self._encode_from_shortcut())
        self.bind("<Escape>", lambda event: self._cancel_from_shortcut())
        self.bind("<F5>", lambda event: self._reload_frame_from_shortcut())

    def _load_from_shortcut(self) -> None:
        import gui_callbacks

        gui_callbacks.load_video_callback(self)

    def _encode_from_shortcut(self) -> None:
        import gui_callbacks

        gui_callbacks.develop_callback(self)

    def _cancel_from_shortcut(self) -> None:
        import gui_callbacks

        gui_callbacks.cancel_callback(self)

    def _reload_frame_from_shortcut(self) -> None:
        import gui_callbacks

        gui_callbacks.reload_still_callback(self)

    def _initialize_async(self) -> None:
        self.app_temp_dir = utils.create_temp_directory()
        if not self.app_temp_dir:
            self._fatal("Startup error", "Could not create a temporary working folder.")
            return
        self.app_settings = utils.load_app_settings()
        self.perf_history = utils.read_perf_log()
        # Probing the encoder for 10-bit support spawns FFmpeg once; do it off
        # the UI thread so the first plan never waits on it.
        threading.Thread(target=utils.supports_ten_bit_hevc, daemon=True).start()
        threading.Thread(target=self._check_updates, daemon=True).start()
        self.ui_update_queue.put(lambda: gui_updaters.display_welcome_screen(self))

    def _check_updates(self) -> None:
        update = utils.check_for_updates(config.APP_VERSION, self.app_settings)
        if update:
            self.ui_update_queue.put(lambda: self._show_update_prompt(update))

    # --- Event pump --------------------------------------------------------
    def _process_ui_queue(self) -> None:
        ui_runtime.drain_queue(self)
        try:
            if not self.winfo_exists():
                return
            self.after(
                ui_runtime.frame_delay(self.ui_update_queue.qsize()), self._process_ui_queue
            )
        except Exception:
            logger.debug("UI queue pump stopped: the window is closing.")

    # --- Refresh requests --------------------------------------------------
    def request_estimate_refresh(self) -> None:
        self.coalescer.request("estimate", self._update_estimates)

    def request_plan_refresh(self) -> None:
        self.coalescer.request("plan", self._refresh_plan)

    def request_state_refresh(self) -> None:
        self.coalescer.request("state", self._update_ui_state)

    def request_preview_refresh(self) -> None:
        self.coalescer.request(
            "preview", lambda: gui_updaters.redraw_preview(self), delay_ms=60
        )

    def _refresh_plan(self) -> None:
        gui_updaters.update_plan_preview(self)
        self._update_estimates()

    # --- Workspace mode ----------------------------------------------------
    def set_mode(self, mode: str, initial: bool = False) -> None:
        mode = "advanced" if mode == "advanced" else "simple"
        if mode == self.mode and not initial:
            return
        self.mode = mode

        for key, visible in (
            ("simple_panel", mode == "simple"),
            ("advanced_panel", mode == "advanced"),
        ):
            panel = self._get_widget(key)
            if panel is None:
                continue
            panel.pack_forget()
            if visible:
                panel.pack(fill="both", expand=True)

        if switch := self._get_widget("mode_switch"):
            switch.set("Simple" if mode == "simple" else "Advanced")

        gui_updaters.update_mode_hints(self)
        gui_updaters.update_advanced_speed_slider(self)
        self.request_plan_refresh()
        self.request_state_refresh()
        logger.info("Workspace: %s", mode)

    # --- Widget access -----------------------------------------------------
    def _get_widget(self, ref: Any) -> Any | None:
        if isinstance(ref, weakref.ReferenceType):
            widget = ref()
        elif isinstance(ref, str):
            widget = self.widget_refs.get(ref)
            widget = widget() if isinstance(widget, weakref.ReferenceType) else widget
        else:
            widget = ref
        if isinstance(widget, (ctk.CTkBaseClass, tk.Widget)):
            try:
                return widget if widget.winfo_exists() else None
            except tk.TclError:
                return None
        return None

    def _set_widget_state(self, key: str, state: str) -> None:
        if self._state_cache.get(key) == state:
            return
        widget = self._get_widget(key)
        if widget is None:
            return
        try:
            widget.configure(state=state)
        except (tk.TclError, ValueError):
            return
        self._state_cache[key] = state

    def _set_status(self, message: str) -> None:
        trimmed = message if len(message) <= 160 else f"{message[:157]}…"
        if trimmed == self._status_text:
            return
        self._status_text = trimmed
        if label := self._get_widget("status_label"):
            label.configure(text=trimmed)

    def _update_destination_label(self) -> None:
        if label := self._get_widget("dest_label"):
            path = self.destination_path or (
                os.path.dirname(self.input_file_original)
                if self.input_file_original
                else "source folder"
            )
            label.configure(text=f"Destination: {path}")

    # --- Derived state -----------------------------------------------------
    def source_facts(self) -> planner.SourceFacts:
        return planner.SourceFacts.from_info(self.input_file_info)

    def _has_multiple_frames(self) -> bool:
        return len(self.preview_stills_paths) > 1

    def selected_preset_ids(self) -> list[str]:
        return [
            *self.selected_standard_presets,
            *self.selected_workflow_presets,
            *self.selected_fast_presets,
        ]

    def _update_ui_state(self) -> None:
        idle = not self.is_processing
        loaded = self.is_video_loaded
        simple = self.mode == "simple"
        has_presets = bool(self.selected_preset_ids())

        ready = idle and loaded and (simple or has_presets)
        for key, state in (
            ("load_button", "normal" if idle else "disabled"),
            ("dest_button", "normal" if idle else "disabled"),
            ("qc_button", "normal" if idle else "disabled"),
            ("develop_button", "normal" if ready else "disabled"),
            ("add_queue_button", "normal" if ready else "disabled"),
            (
                "cancel_button",
                "normal" if not idle and not self.cancel_requested else "disabled",
            ),
            ("prev_button", "normal" if loaded and self._has_multiple_frames() else "disabled"),
            ("next_button", "normal" if loaded and self._has_multiple_frames() else "disabled"),
            ("reload_button", "normal" if loaded and idle else "disabled"),
            ("mux_button", "normal" if idle else "disabled"),
            ("audio_only_button", "normal" if idle else "disabled"),
        ):
            self._set_widget_state(key, state)

        interactive = "normal" if idle and loaded else "disabled"
        for group in (
            "meta_entries",
            "preset_buttons",
            "workflow_buttons",
            "fast_preset_buttons",
        ):
            for ref in self.widget_refs.get(group, {}).values():
                self._set_ref_state(ref, interactive)
        for key in (
            "source_material_slider",
            "quality_level_slider",
            "advanced_speed_slider",
            "crop_menu",
            "custom_crop_entry",
            "stills_check",
        ):
            self._set_widget_state(key, interactive)

        # Cancel is only destructive while something runs; keep its outline
        # quiet when it does nothing.
        cancel = self._get_widget("cancel_button")
        if cancel is not None:
            cancel.configure(
                border_color=(
                    config.Theme.ERROR if not idle and not self.cancel_requested
                    else config.Theme.BORDER
                )
            )

        # The downmix switch is only meaningful for surround sources.
        channels = int(
            (self.input_file_info.get("audio_stream") or {}).get("channels", 0) or 0
        )
        self._set_widget_state(
            "downmix_check", "normal" if interactive == "normal" and channels > 2 else "disabled"
        )

    def _set_ref_state(self, ref: Any, state: str) -> None:
        widget = self._get_widget(ref)
        if widget is None:
            return
        try:
            if widget.cget("state") != state:
                widget.configure(state=state)
        except (tk.TclError, ValueError):
            pass

    # --- Estimates ---------------------------------------------------------
    def _update_estimates(self) -> None:
        if not self.is_video_loaded:
            gui_updaters.update_estimates_display(self)
            return

        facts = self.source_facts()
        if self.mode == "simple":
            plan = gui_tasks.build_guided_plan(self)
            estimate = planner.estimate(plan, facts, self.perf_history)
            note: str | None = (
                f"CRF {plan.crf}"
                if plan.rate_control == "crf"
                else f"{plan.bitrate_kbps or 0} kbps · 2-pass"
            )
            gui_updaters.update_estimates_display(
                self, estimate.size_mb, estimate.seconds, estimate.bitrate_kbps, note
            )
            return

        preset_ids = self.selected_preset_ids()
        if not preset_ids:
            gui_updaters.update_estimates_display(self)
            return

        total_size = total_seconds = total_bitrate = 0.0
        single_crf: int | None = None
        for preset_id in preset_ids:
            preset = (
                config.STANDARD_PRESETS.get(preset_id)
                or config.WORKFLOW_PRESETS.get(preset_id)
                or config.FAST_PRESETS.get(preset_id)
            )
            if not preset:
                continue
            plan = planner.plan_from_preset(
                preset_id,
                preset,
                facts,
                quality_level=self.quality_level_var.get(),
                resolution=gui_panels.resolution_key(self),
                target_mb=gui_tasks.target_size_mb(self) if preset_id == "THE_JOB" else 0.0,
                source_material=self.source_material_var.get(),
            )
            estimate = planner.estimate(plan, facts, self.perf_history)
            total_size += estimate.size_mb
            total_seconds += estimate.seconds
            total_bitrate += estimate.bitrate_kbps
            single_crf = plan.crf if len(preset_ids) == 1 else None

        note = f"CRF {single_crf}" if single_crf else None
        gui_updaters.update_estimates_display(
            self,
            total_size if total_size > 0 else None,
            total_seconds,
            total_bitrate,
            note,
        )

    # --- Task orchestration ------------------------------------------------
    def _start_processing_task(
        self,
        description: str,
        task_func: Callable[..., None],
        args_for_task: tuple = (),
        suppress_encode_progress: bool = False,
    ) -> None:
        if self.is_processing:
            self._show_warning("Busy", f"Already running: {self.processing_task_description}")
            return

        self.is_processing = True
        self.is_preparing = suppress_encode_progress
        gui_updaters.reset_progress(self)
        self.processing_task_description = description
        self.cancel_requested = False
        self.process_holder.clear()
        self._update_ui_state()
        gui_updaters.start_busy_animation(self, f"{description}…")

        def runner(app_ref: weakref.ReferenceType, *task_args: Any) -> None:
            app = app_ref()
            try:
                if app is not None:
                    task_func(app, *task_args)
            except OperationCancelledError as exc:
                logger.info("Task %r cancelled: %s", description, exc)
                if app is not None:
                    app.ui_update_queue.put(
                        lambda: gui_updaters.handle_status_update(app, "Cancelled.")
                    )
            except Exception as exc:
                logger.exception("Task %r failed", description)
                if app is not None:
                    app.ui_update_queue.put(
                        lambda message=str(exc): app._show_error("Task failed", message)
                    )
            finally:
                if app is not None:
                    app.ui_update_queue.put(app._finish_processing_task)

        threading.Thread(
            target=runner, args=(weakref.ref(self), *args_for_task), daemon=True
        ).start()

    def _finish_processing_task(self) -> None:
        cancelled = self.cancel_requested
        self.is_processing = False
        self.is_preparing = False
        self.processing_task_description = ""
        self.current_encoding_job_description = ""
        self.cancel_requested = False
        self.process_holder.clear()

        gui_updaters.stop_busy_animation(self)
        if label := self._get_widget("progress_text_label"):
            label.configure(text="")
        if label := self._get_widget("progress_eta_label"):
            label.configure(text="")
        if label := self._get_widget("progress_elapsed_label"):
            label.configure(text="")
        if button := self._get_widget("cancel_button"):
            button.configure(text="Cancel")

        self._update_ui_state()
        self.request_estimate_refresh()
        self._set_status("Cancelled." if cancelled else "Ready.")

    # --- Reset -------------------------------------------------------------
    def reset_to_load_state(self, filepath: str | None = None) -> None:
        self.input_file_original = filepath
        self.input_file_info = {}
        self.is_video_loaded = False
        self.batch_queue.clear()
        self.preview_stills_paths = []
        self.preview_stills_timestamps = []
        self.preview_stills_colors = {}
        self.current_preview_index = -1
        self._preview_source = None
        self._preview_composed = None
        self._preview_photo = None
        self._last_preview_key = None

        self.metadata = dict.fromkeys(config.METADATA_USER_FIELDS, "")
        for ref in self.widget_refs.get("meta_entries", {}).values():
            if entry := self._get_widget(ref):
                entry.delete(0, "end")

        self._reset_ui_for_new_job()
        gui_panels.update_queue_display(self)
        gui_updaters.display_welcome_screen(self)
        self.request_plan_refresh()
        self.request_state_refresh()

    def _reset_ui_for_new_job(self) -> None:
        self.selected_standard_presets.clear()
        self.selected_fast_presets.clear()
        self.selected_workflow_presets.clear()
        gui_updaters.update_preset_button_styles(self)
        self.quality_level_var.set(config.Quality.DEFAULT_LEVEL)
        gui_updaters.update_quality_slider(self)

    # --- Pre-flight --------------------------------------------------------
    def _pre_flight_checks(self, jobs: list[dict[str, Any]]) -> bool:
        if not jobs:
            self._show_error("Nothing to do", "The queue is empty.")
            return False

        for job in jobs:
            clean, errors = validators.validate_metadata_dict(job.get("metadata") or {})
            job["metadata"] = clean

            if job.get("crop_mode") == "Custom":
                _, crop_error = validators.validate_crop_string(job.get("custom_crop_string"))
                if crop_error:
                    self._show_error(
                        "Invalid crop",
                        f"{os.path.basename(job.get('input_file', ''))}: {crop_error}",
                    )
                    return False

            if job.get("mode") == "advanced" and (
                errors.get("title") or errors.get("year")
            ):
                title = os.path.basename(job.get("input_file", "this job"))
                missing = ", ".join(
                    field.title() for field in ("title", "year") if errors.get(field)
                )
                if not messagebox.askyesno(
                    "Metadata incomplete",
                    f"{title} is missing: {missing}.\n\nThe file name will fall back "
                    "to generic values. Encode anyway?",
                    parent=self,
                    icon="question",
                ):
                    return False
        return True

    # --- Closing -----------------------------------------------------------
    def on_closing(self) -> None:
        if self.is_processing and not messagebox.askyesno(
            "Quit while encoding?",
            "An encode is running. Cancel it and quit?",
            parent=self,
            icon="warning",
        ):
            return
        if self.is_processing:
            self.cancel_requested = True
            for process in list(self.process_holder):
                utils.terminate_process(process, "FFmpeg")

        if self.qc_window is not None and self.qc_window.winfo_exists():
            self.qc_window.destroy()
        utils.cleanup_temp_directory(self.app_temp_dir)
        utils.save_app_settings(self.app_settings)
        logger.info("%s closed.", config.APP_NAME)
        self.destroy()

    # --- Dialogs -----------------------------------------------------------
    def _show_error(self, title: str, message: str) -> None:
        logger.error("UI error [%s] %s", title, message.replace(os.linesep, " "))
        messagebox.showerror(title, message, parent=self)

    def _show_warning(self, title: str, message: str) -> None:
        logger.warning("UI warning [%s] %s", title, message.replace(os.linesep, " "))
        messagebox.showwarning(title, message, parent=self)

    def _show_info(self, title: str, message: str) -> None:
        logger.info("UI info [%s] %s", title, message.replace(os.linesep, " "))
        messagebox.showinfo(title, message, parent=self)

    def _show_update_prompt(self, update: dict[str, Any]) -> None:
        choice = ui_components.UpdateDialog.show(self, update)
        if choice == "skip":
            self.app_settings["update_skipped_version"] = update.get("latest_version")
        utils.save_app_settings(self.app_settings)

    def _fatal(self, title: str, message: str) -> None:
        logger.critical("%s: %s", title, message)
        try:
            self.withdraw()
            messagebox.showerror(title, message, parent=self)
        except Exception:
            logger.debug("Could not show the fatal dialog on the main window.")
        sys.exit(1)


def main() -> None:
    app = App()
    app.mainloop()


if __name__ == "__main__":
    if "--version" in sys.argv:
        print(f"{config.APP_NAME} {config.APP_VERSION_LABEL}")
        sys.exit(0)
    try:
        main()
    except Exception as exc:
        logging.basicConfig(level=logging.CRITICAL, format="%(asctime)s %(levelname)s %(message)s")
        logging.critical("Fatal startup error", exc_info=True)
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "Fatal error",
            "Pink Robin Encoder could not start.\n\n"
            f"{exc}\n\nSee the log in Documents for details.",
        )

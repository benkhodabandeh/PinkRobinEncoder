# gui_callbacks.py
"""
Widget callbacks. Each function is a thin translation from a user action into
application state plus a coalesced refresh, so no callback does heavy work on
the UI thread.
"""

from __future__ import annotations

import logging
import os
import webbrowser
from tkinter import filedialog, messagebox
from typing import TYPE_CHECKING, Any

import customtkinter as ctk

if TYPE_CHECKING:
    from app import App

import a11y
import config
import gui_panels
import gui_tasks
import gui_updaters
import ui_components
import utils
import validators

logger = logging.getLogger(__name__)


# --- Window and mode -------------------------------------------------------
def switch_mode_callback(app: App, label: str) -> None:
    app.set_mode("advanced" if label == "Advanced" else "simple")


# --- Source and destination ------------------------------------------------
def load_video_callback(app: App) -> None:
    filepath = filedialog.askopenfilename(
        title="Select a video file",
        filetypes=(("Video files", "*.mp4 *.mkv *.mov *.avi"), ("All files", "*.*")),
        parent=app,
    )
    if not filepath:
        return
    clean, error = validators.validate_input_video_path(filepath)
    if error:
        app._show_error("Cannot load this file", error)
        return

    app.reset_to_load_state(clean)
    app._update_destination_label()
    app._start_processing_task(
        description=f"Loading {os.path.basename(clean)}",
        task_func=gui_tasks.load_video_task,
    )


def select_destination_callback(app: App) -> None:
    initial = (
        os.path.dirname(app.input_file_original)
        if app.input_file_original
        else os.path.expanduser("~")
    )
    folder = filedialog.askdirectory(
        title="Select destination folder", initialdir=initial, parent=app
    )
    if not folder:
        return
    clean, error = validators.validate_destination_dir(folder)
    if error:
        app._show_error("Cannot use this folder", error)
        return
    app.destination_path = clean
    app._update_destination_label()


def open_qc_tool_callback(app: App) -> None:
    if app.qc_window is None or not app.qc_window.winfo_exists():
        from qc_tool import QCToolWindow

        app.qc_window = QCToolWindow(app)
        app.qc_window.focus()
    else:
        app.qc_window.lift()
        app.qc_window.focus()


# --- Guided answers --------------------------------------------------------
def simple_quality_callback(app: App, label: str) -> None:
    app.simple_quality_var.set(label)
    hint = config.QUALITY_INTENTS[gui_panels.QUALITY_LABELS[label]]["hint"]
    if widget := app._get_widget("simple_quality_hint"):
        widget.configure(text=hint)
    app.request_plan_refresh()


def simple_speed_callback(app: App, label: str) -> None:
    app.simple_speed_var.set(label)
    hint = config.SPEED_BUDGETS[gui_panels.SPEED_LABELS[label]]["hint"]
    if widget := app._get_widget("simple_speed_hint"):
        widget.configure(text=hint)
    app.request_plan_refresh()


def codec_callback(app: App, label: str) -> None:
    app.codec_var.set(label)
    hint = config.CODEC_PREFERENCES[gui_panels.CODEC_LABELS[label]]["hint"]
    if widget := app._get_widget("codec_hint"):
        widget.configure(text=hint)
    app.request_plan_refresh()


def advanced_speed_callback(app: App, key: str) -> None:
    budget = config.SPEED_BUDGETS.get(key, config.SPEED_BUDGETS[config.DEFAULT_SPEED_BUDGET])
    app.advanced_speed_var.set(key)
    if widget := app._get_widget("advanced_speed_label"):
        widget.configure(text=budget["label"])
    app.request_plan_refresh()


def open_project_link_callback(app: App) -> None:
    webbrowser.open(config.PROJECT_URL)


def resolution_callback(app: App, label: str) -> None:
    app.resolution_var.set(label)
    gui_updaters.update_resolution_hint(app)
    app.request_plan_refresh()


def target_mode_callback(app: App, label: str) -> None:
    app.target_mode_var.set(label)
    _refresh_target_controls(app)
    app.request_plan_refresh()


def target_size_entry_callback(app: App) -> None:
    app.request_plan_refresh()


def toggle_mb_entry_callback(app: App) -> None:
    """Right-clicking the Target Size preset asks for a new size."""
    if not app.is_video_loaded:
        return
    clean, error = validators.validate_target_mb(
        ui_components.InputDialog.get_input(
            app,
            "Target size",
            "Target file size in MB:",
            initial_value=app.target_mb_var.get(),
        ),
        float(config.WORKFLOW_PRESETS["THE_JOB"]["default_target_mb"]),
    )
    if error and clean == config.WORKFLOW_PRESETS["THE_JOB"]["default_target_mb"]:
        app._show_error("Invalid size", error)
        return
    app.target_mb_var.set(str(int(clean)))
    if error:
        app._show_warning("Size adjusted", error)
    gui_updaters.update_mb_button_display(app)
    app.target_mode_var.set(config.TARGET_MODES["size"]["label"])
    _refresh_target_controls(app)
    app.request_plan_refresh()


def _refresh_target_controls(app: App) -> None:
    mode = gui_panels.target_mode_key(app)
    holder = app._get_widget("simple_size_holder")
    if holder:
        if mode == "size":
            holder.grid()
        else:
            holder.grid_remove()
    if widget := app._get_widget("simple_target_hint"):
        widget.configure(text=config.TARGET_MODES[mode]["hint"])


# --- Advanced controls -----------------------------------------------------
def metadata_entry_callback(app: App, event: Any, field: str) -> None:
    if isinstance(event.widget, ctk.CTkEntry):
        app.metadata[field] = event.widget.get()
        app.request_estimate_refresh()
        app.request_state_refresh()


def preset_button_callback(app: App, preset_id: str) -> None:
    if preset_id in config.STANDARD_PRESETS:
        target = app.selected_standard_presets
    elif preset_id in config.FAST_PRESETS:
        target = app.selected_fast_presets
    else:
        target = app.selected_workflow_presets

    if preset_id in target:
        target.discard(preset_id)
        state = "deselected"
    else:
        target.add(preset_id)
        state = "selected"

    gui_updaters.update_preset_button_styles(app)
    app.request_estimate_refresh()
    app.request_state_refresh()

    preset = (
        config.STANDARD_PRESETS.get(preset_id)
        or config.FAST_PRESETS.get(preset_id)
        or config.WORKFLOW_PRESETS.get(preset_id, {})
    )
    a11y.announce(app, f"{preset.get('name', preset_id)} {state}.")


def source_material_callback(app: App, source_key: str) -> None:
    app.source_material_var.set(source_key)
    gui_updaters.update_source_slider(app)
    app.request_estimate_refresh()


def quality_slider_callback(app: App, level_index: int) -> None:
    level = config.Quality.LEVELS[int(level_index)]
    app.quality_level_var.set(level)
    gui_updaters.update_quality_slider(app)
    app.request_estimate_refresh()


def crop_mode_callback(app: App, choice: str) -> None:
    app.crop_mode_var.set(choice)
    if entry := app._get_widget("custom_crop_entry"):
        if choice == "Custom":
            entry.pack(fill="x", pady=(6, 0))
        else:
            entry.pack_forget()
    app.request_estimate_refresh()
    app.request_preview_refresh()


def custom_crop_entry_callback(app: App) -> None:
    app.request_estimate_refresh()
    app.request_preview_refresh()


# --- Tools -----------------------------------------------------------------
def mux_callback(app: App) -> None:
    video_file = filedialog.askopenfilename(
        title="Select video file",
        filetypes=(("Video files", "*.mp4 *.mkv"), ("All files", "*.*")),
        parent=app,
    )
    if not video_file:
        return
    audio_file = filedialog.askopenfilename(
        title="Select audio file",
        filetypes=(("Audio files", "*.m4a *.aac *.ac3 *.wav"), ("All files", "*.*")),
        parent=app,
    )
    if not audio_file:
        return
    output_file = filedialog.asksaveasfilename(
        title="Save muxed file",
        defaultextension=".mp4",
        filetypes=(("MP4 container", "*.mp4"),),
        parent=app,
    )
    if not output_file:
        return
    app._start_processing_task(
        description="Muxing",
        task_func=gui_tasks.mux_task,
        args_for_task=(video_file, audio_file, output_file),
    )


def audio_only_callback(app: App) -> None:
    input_file = filedialog.askopenfilename(
        title="Select input file", filetypes=(("All files", "*.*"),), parent=app
    )
    if not input_file:
        return
    output_file = filedialog.asksaveasfilename(
        title="Save audio file",
        defaultextension=".m4a",
        filetypes=(("AAC audio", "*.m4a"),),
        parent=app,
    )
    if not output_file:
        return
    app._start_processing_task(
        description="Encoding audio",
        task_func=gui_tasks.audio_only_task,
        args_for_task=(input_file, output_file),
    )


# --- Queue and encoding ----------------------------------------------------
def add_to_queue_callback(app: App) -> None:
    if not app.is_video_loaded:
        app._show_warning("Nothing to queue", "Load a video first.")
        return
    job = gui_tasks.create_job_from_current_state(app)
    if not job:
        app._show_warning(
            "Nothing to queue",
            "Select at least one preset in Advanced mode before queueing.",
        )
        return
    app.batch_queue.append(job)
    gui_panels.update_queue_display(app)
    app._reset_ui_for_new_job()
    app.request_state_refresh()
    ui_runtime_toast(app, "Queued", f"'{job['metadata'].get('title', 'Job')}' is ready to encode.")


def develop_callback(app: App) -> None:
    jobs: list[dict[str, Any]] = []
    if app.batch_queue:
        jobs = list(app.batch_queue)
        app.batch_queue.clear()
        gui_panels.update_queue_display(app)
    elif app.is_video_loaded:
        job = gui_tasks.create_job_from_current_state(app)
        if not job:
            app._show_warning(
                "Nothing to encode",
                "Select at least one preset in Advanced mode, or switch to Simple.",
            )
            return
        jobs.append(job)
    else:
        app._show_error("Nothing to encode", "Load a video first.")
        return

    if not app._pre_flight_checks(jobs):
        app.batch_queue = jobs
        gui_panels.update_queue_display(app)
        return

    app._start_processing_task(
        description=f"Encoding {len(jobs)} job(s)",
        task_func=gui_tasks.run_development_batch_task,
        args_for_task=(jobs,),
    )


def cancel_callback(app: App) -> None:
    if not app.is_processing or app.cancel_requested:
        return
    if not messagebox.askyesno(
        "Cancel the encode?",
        "The current encode will stop and its partial output is removed.",
        parent=app,
        icon="warning",
    ):
        return
    app.cancel_requested = True
    logger.info("Cancellation requested.")
    for process in list(app.process_holder):
        utils.terminate_process(process, "FFmpeg")
    if button := app._get_widget("cancel_button"):
        button.configure(state="disabled", text="Cancelling…")


# --- Queue management ------------------------------------------------------
def remove_from_queue_callback(app: App, job_id: str) -> None:
    app.batch_queue = [job for job in app.batch_queue if job.get("job_id") != job_id]
    gui_panels.update_queue_display(app)
    app.request_state_refresh()


def move_queue_item_callback(app: App, job_id: str, direction: int) -> None:
    try:
        index = next(
            i for i, job in enumerate(app.batch_queue) if job.get("job_id") == job_id
        )
    except StopIteration:
        logger.warning("Queue item %s is gone.", job_id)
        return
    new_index = index + direction
    if 0 <= new_index < len(app.batch_queue):
        app.batch_queue.insert(new_index, app.batch_queue.pop(index))
        gui_panels.update_queue_display(app)


def reopen_job_callback(app: App, job_id: str) -> None:
    job = next((item for item in app.batch_queue if item.get("job_id") == job_id), None)
    if not job:
        return
    if app.is_processing:
        app._show_warning("Busy", "Finish the current encode before editing the queue.")
        return
    if app.is_video_loaded and app.input_file_original != job.get("input_file"):
        if not messagebox.askyesno(
            "Load a different video?",
            "This queued job belongs to another file. Loading it replaces the "
            "current video and settings. Continue?",
            parent=app,
        ):
            return

    remove_from_queue_callback(app, job_id)
    app.set_mode(str(job.get("mode", "advanced")))
    app.reset_to_load_state(job.get("input_file"))
    app.after(50, lambda: _restore_job(app, job))


def _restore_job(app: App, job: dict[str, Any]) -> None:
    gui_updaters.handle_set_video_info(app, job.get("input_file_info") or {})
    gui_updaters.handle_set_metadata_from_dict(app, job.get("metadata") or {})

    app.source_material_var.set(job.get("source_material", config.DEFAULT_SOURCE_MATERIAL))
    gui_updaters.update_source_slider(app)
    app.quality_level_var.set(job.get("quality_level", config.Quality.DEFAULT_LEVEL))
    gui_updaters.update_quality_slider(app)

    app.crop_mode_var.set(job.get("crop_mode", config.DEFAULT_CROP_MODE))
    app.custom_crop_var.set(job.get("custom_crop_string", ""))
    crop_mode_callback(app, app.crop_mode_var.get())

    app.is_downmix_enabled.set(bool(job.get("is_downmix_enabled")))
    app.is_stills_enabled.set(bool(job.get("is_stills_enabled", True)))
    app.target_mb_var.set(str(job.get("target_mb_val", app.target_mb_var.get())))

    guided = job.get("guided") or {}
    app.simple_quality_var.set(
        guided.get("quality", config.QUALITY_INTENTS[config.DEFAULT_QUALITY_INTENT]["label"])
    )
    app.simple_speed_var.set(
        guided.get("speed", config.SPEED_BUDGETS[config.DEFAULT_SPEED_BUDGET]["label"])
    )
    app.resolution_var.set(
        guided.get(
            "resolution",
            config.EXPORT_RESOLUTIONS[config.DEFAULT_EXPORT_RESOLUTION]["label"],
        )
    )
    app.target_mode_var.set(
        guided.get("target_mode", config.TARGET_MODES[config.DEFAULT_TARGET_MODE]["label"])
    )

    app.selected_standard_presets = set(job.get("selected_standard_presets", ()))
    app.selected_fast_presets = set(job.get("selected_fast_presets", ()))
    app.selected_workflow_presets = set(job.get("selected_workflow_presets", ()))
    gui_updaters.update_preset_button_styles(app)
    gui_updaters.update_mode_hints(app)
    _refresh_target_controls(app)
    app.request_plan_refresh()
    app.request_estimate_refresh()
    app.request_state_refresh()


# --- Preview ---------------------------------------------------------------
def navigate_preview_callback(app: App, direction: int) -> None:
    count = len(app.preview_stills_paths)
    if count <= 1:
        return
    app.current_preview_index = (app.current_preview_index + direction) % count
    gui_updaters.display_preview_image(app, app.preview_stills_paths[app.current_preview_index])
    gui_updaters.update_frame_counter(app)
    gui_updaters.handle_status_update(
        app, f"Frame {app.current_preview_index + 1} of {count}"
    )


def reload_still_callback(app: App) -> None:
    if not app.is_video_loaded or app.current_preview_index < 0:
        return
    button = app._get_widget("reload_button")
    if button is not None and not app.is_processing:
        button.configure(text="Grabbing…")
    app._start_processing_task(
        description="Grabbing a new frame",
        task_func=gui_tasks.reload_single_preview_task,
        args_for_task=(app.current_preview_index,),
    )


def preview_resize_callback(app: App, event: Any) -> None:
    """Redraw the preview once a resize settles."""
    canvas = app._get_widget("preview_canvas")
    if canvas is None:
        return
    if event is not None and getattr(event, "widget", None) not in (None, canvas):
        return
    try:
        size = (int(event.width), int(event.height)) if event is not None else None
    except (TypeError, ValueError, AttributeError):
        size = None
    if size and getattr(app, "_last_preview_size", None) == size:
        return
    if size:
        app._last_preview_size = size
    app.coalescer.request("preview", lambda: gui_updaters.redraw_preview(app), delay_ms=120)


def ui_runtime_toast(app: App, title: str, message: str) -> None:
    from ui_runtime import show_toast

    show_toast(app, title, message)

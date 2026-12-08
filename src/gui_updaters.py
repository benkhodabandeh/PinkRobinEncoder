# gui_updaters.py
"""
Main-thread rendering. Every function here is called from the UI queue or a
callback, never from a worker thread.
"""

from __future__ import annotations

import logging
import os
import tkinter as tk
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageTk

if TYPE_CHECKING:
    from app import App

import analysis
import config
import gui_panels
import gui_tasks
import planner
import ui_components
import utils

logger = logging.getLogger(__name__)


# --- Status and progress ---------------------------------------------------
def handle_status_update(app: App, message: str) -> None:
    _stop_status_pulse(app)
    app._set_status(message)


def handle_encoding_progress_update(app: App, progress_data: dict[str, Any]) -> None:
    if app.is_preparing:
        return

    percent = float(progress_data.get("overall_progress", 0.0))
    status = (
        f"Encoding {progress_data.get('job_num_str', '')} "
        f"{progress_data.get('job_description', '')} "
        f"@ {progress_data.get('speed', '--')} "
        f"[{progress_data.get('progress_text', '')}]"
    ).strip()
    handle_status_update(app, " ".join(status.split()))

    animate_progress(app, percent)

    _set_text(app, "progress_eta_label", f"ETA {progress_data.get('total_eta_str', '--:--:--')}")
    _set_text(
        app, "progress_elapsed_label", f"Elapsed {progress_data.get('elapsed_str', '--:--:--')}"
    )


def handle_simple_progress_update(app: App, value: float) -> None:
    animate_progress(app, value)


# --- Progress animation ----------------------------------------------------
def reset_progress(app: App) -> None:
    """Clear the bar and invalidate any in-flight easing tick."""
    _cancel_progress_animation(app)
    app._progress_value = 0.0
    app._progress_target = 0.0
    app._progress_token = object()
    if bar := app._get_widget("progress_bar"):
        bar.set(0)
    _set_text(app, "progress_text_label", "")


def _cancel_progress_animation(app: App) -> None:
    job = getattr(app, "_progress_anim_job", None)
    if job is not None:
        try:
            app.after_cancel(job)
        except (ValueError, tk.TclError):
            pass
    app._progress_anim_job = None


def animate_progress(app: App, percent: float) -> None:
    """Move the bar toward ``percent`` smoothly and never backwards.

    FFmpeg reports in coarse blocks, so snapping to each report makes the bar
    jump and stall. The displayed value instead eases toward the newest
    position at frame rate, and the target is clamped monotonic per task.
    """
    set_progress_visible(app, True)
    bar = app._get_widget("progress_bar")
    if bar is not None:
        try:
            if app._progress_mode != "determinate":
                bar.stop()
                bar.configure(mode="determinate")
                app._progress_mode = "determinate"
                app._progress_value = 0.0
        except (tk.TclError, ValueError):
            return

    try:
        percent = max(0.0, min(100.0, float(percent)))
    except (TypeError, ValueError):
        return
    if percent > app._progress_target:
        app._progress_target = percent
    if app._progress_anim_job is None:
        _progress_tick(app, app._progress_token)


def _progress_tick(app: App, token: object | None) -> None:
    app._progress_anim_job = None
    if getattr(app, "_progress_token", None) is not token:
        return
    if not app.winfo_exists():
        return

    value = app._progress_value
    target = app._progress_target
    if target - value > 0.01:
        step = max((target - value) * config.PROGRESS_EASE, config.PROGRESS_MIN_STEP)
        app._progress_value = min(target, value + step)
        value = app._progress_value

    bar = app._get_widget("progress_bar")
    if bar is not None:
        bar.set(value / 100.0)
    _set_text(app, "progress_text_label", f"{min(100, int(value))}%")

    if app._progress_value < app._progress_target:
        try:
            app._progress_anim_job = app.after(
                config.PROGRESS_FRAME_MS, lambda: _progress_tick(app, token)
            )
        except (ValueError, tk.TclError):
            app._progress_anim_job = None


def set_progress_visible(app: App, visible: bool) -> None:
    """The footer reserves no space for progress while nothing is running."""
    container = app._get_widget("progress_container")
    if container is None or app._progress_visible == visible:
        return
    app._progress_visible = visible
    if visible:
        container.grid()
    else:
        container.grid_remove()


def _stop_status_pulse(app: App) -> None:
    job = getattr(app, "_status_pulse_job", None)
    if job is not None:
        try:
            app.after_cancel(job)
        except (ValueError, tk.TclError):
            pass
    app._status_pulse_job = None


def _pulse_status(app: App, base: str, step: int, token: object) -> None:
    if getattr(app, "_status_pulse_token", None) is not token:
        return
    if not app.winfo_exists():
        return
    app._set_status(f"{base}{'.' * (step % 4)}")
    app._status_pulse_job = app.after(
        config.STATUS_PULSE_MS, lambda: _pulse_status(app, base, step + 1, token)
    )


def start_busy_animation(app: App, message: str = "Working…") -> None:
    """Indeterminate bar plus a slowly breathing status line."""
    _stop_status_pulse(app)
    reset_progress(app)
    set_progress_visible(app, True)
    base = message.rstrip(". ")
    token = object()
    app._status_pulse_token = token
    app._set_status(f"{base}.")
    app._status_pulse_job = app.after(
        config.STATUS_PULSE_MS, lambda: _pulse_status(app, base, 1, token)
    )
    bar = app._get_widget("progress_bar")
    if bar is not None:
        bar.configure(mode="indeterminate")
        bar.start()
        app._progress_mode = "indeterminate"


def stop_busy_animation(app: App) -> None:
    _stop_status_pulse(app)
    app._status_pulse_token = None
    _cancel_progress_animation(app)
    app._progress_token = None
    app._progress_value = 0.0
    app._progress_target = 0.0
    bar = app._get_widget("progress_bar")
    if bar is not None:
        bar.stop()
        bar.configure(mode="determinate")
        bar.set(0)
    app._progress_mode = "determinate"
    set_progress_visible(app, False)
    if button := app._get_widget("reload_button"):
        button.configure(text="New frame")


def _set_text(app: App, key: str, text: str) -> None:
    widget = app._get_widget(key)
    if widget is not None and widget.cget("text") != text:
        widget.configure(text=text)


# --- Preview ---------------------------------------------------------------
def display_welcome_screen(app: App) -> None:
    canvas = app._get_widget("preview_canvas")
    if canvas is None:
        return
    width, height = canvas.winfo_width(), canvas.winfo_height()
    if width < 2 or height < 2:
        return
    key = ("welcome", width // 32, height // 32)
    if app._last_preview_key == key:
        return

    canvas.delete("preview")
    canvas.delete("welcome")
    app._preview_photo = None

    y = height / 2 - 40
    if app.logo_photo_image is not None:
        canvas.create_image(
            width / 2, y, anchor="center", image=app.logo_photo_image, tags="welcome"
        )
        y += app.logo_photo_image.height() / 2 + 26
    else:
        canvas.create_text(
            width / 2,
            y,
            text=config.APP_NAME,
            fill=config.Theme.TEXT_PRIMARY,
            font=config.Theme.FONT_H1,
            tags="welcome",
        )
        y += 42
    canvas.create_text(
        width / 2,
        y,
        text="Load a video to begin.",
        fill=config.Theme.TEXT_SECONDARY,
        font=config.Theme.FONT_BODY,
        tags="welcome",
    )
    app._last_preview_key = key


def _preview_crop(app: App, image: Image.Image) -> tuple[Image.Image, str]:
    mode = app.crop_mode_var.get()
    crop = ""
    if mode == "Auto-Detect":
        crop = app.input_file_info.get("auto_crop_string") or ""
    elif mode == "Custom":
        crop = app.custom_crop_var.get()
    elif mode not in ("None", ""):
        crop, _, _ = utils.get_aspect_ratio_crop_filter(image.width, image.height, mode)

    if crop and "crop=" in crop:
        try:
            width, height, x, y = (int(part) for part in crop.removeprefix("crop=").split(":"))
            box = (x, y, x + width, y + height)
            if box[2] <= image.width and box[3] <= image.height:
                return image.crop(box), crop
        except (ValueError, IndexError):
            logger.warning("Ignoring an unusable preview crop %r", crop)
    return image, crop


def _compose_preview(app: App, path: str) -> tuple[Image.Image, str, tuple[str, ...]]:
    """Return the cropped, palette-annotated frame, reusing the last result."""
    source = app._preview_source
    if source is None or source[0] != path:
        with Image.open(path) as handle:
            image = handle.convert("RGB")
        app._preview_source = (path, image)
        app._preview_composed = None
    else:
        image = source[1]

    cropped, crop = _preview_crop(app, image)
    colors = tuple(app.preview_stills_colors.get(path) or [])
    key = (path, crop, colors)
    composed = app._preview_composed
    if composed is not None and composed[0] == key:
        return composed[1], crop, key[2]
    if colors:
        if annotated := analysis.add_palette_to_still(cropped, colors):
            cropped = annotated
    app._preview_composed = (key, cropped)
    return cropped, crop, key[2]


def display_preview_image(app: App, image_path: str | None) -> None:
    canvas = app._get_widget("preview_canvas")
    if canvas is None:
        return
    if not image_path or not os.path.exists(image_path):
        display_welcome_screen(app)
        return

    canvas_w, canvas_h = canvas.winfo_width(), canvas.winfo_height()
    if canvas_w < 2 or canvas_h < 2:
        return

    try:
        image, crop, colors = _compose_preview(app, image_path)
        scale = min(
            (canvas_w - config.Theme.PREVIEW_PADDING * 2) / image.width,
            (canvas_h - config.Theme.PREVIEW_PADDING * 2) / image.height,
        )
        new_w, new_h = max(1, int(image.width * scale)), max(1, int(image.height * scale))
        key = (image_path, crop, colors, new_w, new_h)
        if app._last_preview_key == key:
            return

        resized = image.resize(
            (new_w, new_h), Image.Resampling.LANCZOS, reducing_gap=3.0
        )
        photo = ImageTk.PhotoImage(resized)
        canvas.delete("preview")
        canvas.delete("welcome")
        canvas.create_image(
            (canvas_w - new_w) / 2,
            (canvas_h - new_h) / 2,
            anchor="nw",
            image=photo,
            tags="preview",
        )
        app._preview_photo = photo
        app._last_preview_key = key
    except Exception:
        logger.exception("Could not render the preview for %r", image_path)


def redraw_preview(app: App) -> None:
    app._last_preview_key = None
    if 0 <= app.current_preview_index < len(app.preview_stills_paths):
        display_preview_image(app, app.preview_stills_paths[app.current_preview_index])
    elif not app.is_video_loaded:
        display_welcome_screen(app)


# --- Style and state -------------------------------------------------------
def update_preset_button_styles(app: App) -> None:
    groups = {
        "preset_buttons": app.selected_standard_presets,
        "fast_preset_buttons": app.selected_fast_presets,
        "workflow_buttons": app.selected_workflow_presets,
    }
    for group, selected in groups.items():
        for preset_id, ref in app.widget_refs.get(group, {}).items():
            button = app._get_widget(ref)
            if button is None:
                continue
            active = preset_id in selected
            if app._preset_styles.get(preset_id) == active:
                continue
            app._preset_styles[preset_id] = active
            button.configure(
                fg_color=config.Theme.PRIMARY if active else "transparent",
                hover_color=config.Theme.PRIMARY_HOVER if active else config.Theme.SURFACE_LIGHT,
                border_color=config.Theme.PRIMARY if active else config.Theme.BORDER,
                text_color=(
                    config.Theme.TEXT_ON_PRIMARY if active else config.Theme.TEXT_PRIMARY
                ),
            )


def update_mb_button_display(app: App) -> None:
    try:
        value = float(app.target_mb_var.get())
        app.target_mb_display_var.set(f"{value:.0f} MB")
    except (TypeError, ValueError):
        app.target_mb_display_var.set("Target Size")


def _sync_slider(
    app: App, slider_key: str, label_key: str, options: list[tuple[Any, str]], value: Any
) -> None:
    slider = app._get_widget(slider_key)
    if slider is not None:
        try:
            index = [key for key, _ in options].index(value)
            if abs(float(slider.get()) - index) > 0.01:
                slider.set(index)
        except (ValueError, IndexError):
            pass
    label = app._get_widget(label_key)
    if label is not None:
        try:
            text = next(text for key, text in options if key == value)
            if label.cget("text") != text:
                label.configure(text=text)
        except StopIteration:
            pass


def update_source_slider(app: App) -> None:
    _sync_slider(
        app,
        "source_material_slider",
        "source_material_label",
        list(config.SOURCE_MATERIAL_OPTIONS.items()),
        app.source_material_var.get(),
    )


def update_advanced_speed_slider(app: App) -> None:
    _sync_slider(
        app,
        "advanced_speed_slider",
        "advanced_speed_label",
        [(key, spec["label"]) for key, spec in config.SPEED_BUDGETS.items()],
        app.advanced_speed_var.get(),
    )


def update_quality_slider(app: App) -> None:
    levels = list(enumerate(config.Quality.LEVELS))
    try:
        index = config.Quality.LEVELS.index(app.quality_level_var.get())
    except ValueError:
        index = config.Quality.LEVELS.index(config.Quality.DEFAULT_LEVEL)
    _sync_slider(app, "quality_level_slider", "quality_level_label", levels, index)


def update_mode_hints(app: App) -> None:
    """Refresh the explanatory text under the guided controls."""
    quality = gui_panels.quality_key(app)
    speed = gui_panels.speed_key(app)
    target = gui_panels.target_mode_key(app)
    for key, text in (
        ("simple_quality_hint", config.QUALITY_INTENTS[quality]["hint"]),
        ("simple_speed_hint", config.SPEED_BUDGETS[speed]["hint"]),
        ("simple_target_hint", config.TARGET_MODES[target]["hint"]),
        ("codec_hint", config.CODEC_PREFERENCES[gui_panels.codec_key(app)]["hint"]),
    ):
        if widget := app._get_widget(key):
            widget.configure(text=text)

    holder = app._get_widget("simple_size_holder")
    if holder is not None:
        if target == "size":
            holder.grid()
        else:
            holder.grid_remove()
    update_resolution_hint(app)


def update_resolution_hint(app: App) -> None:
    """Explain what the selected export size does to this source."""
    facts = app.source_facts()
    selected = gui_panels.resolution_key(app)
    if not app.is_video_loaded or facts.width <= 0:
        text = "Applied as soon as a video is loaded."
    else:
        width, height = gui_tasks.target_dimensions(app)
        if selected == "source":
            text = f"Stays at the source size ({facts.width}×{facts.height})."
        elif height > facts.height:
            text = f"Upscales to {width}×{height} with Lanczos."
        elif height < facts.height:
            text = f"Downscales to {width}×{height} with Lanczos, full chroma."
        else:
            text = f"Matches the source size ({width}×{height})."
    for key in ("simple_resolution_hint", "advanced_resolution_hint"):
        if widget := app._get_widget(key):
            widget.configure(text=text)


# --- Source data -----------------------------------------------------------
def handle_set_video_info(app: App, video_info: dict[str, Any] | None) -> None:
    app.is_video_loaded = bool(video_info)
    if video_info:
        app.input_file_info = video_info
        app._preview_source = None
        app._preview_composed = None
        app._last_preview_key = None

        if button := app._get_widget("load_button"):
            button.configure(fg_color=config.Theme.SUCCESS, text="Video loaded")
        details = video_info.get("source_details_text", "N/A")
        for key in ("source_details_label", "simple_source_label"):
            if label := app._get_widget(key):
                label.configure(text=details, text_color=config.Theme.TEXT_PRIMARY)
        if menu := app._get_widget("crop_menu"):
            menu.set(config.DEFAULT_CROP_MODE)
        if check := app._get_widget("downmix_check"):
            multi_channel = int((video_info.get("audio_stream") or {}).get("channels", 0) or 0) > 2
            check.configure(state="normal" if multi_channel else "disabled")
            if not multi_channel:
                app.is_downmix_enabled.set(False)
    else:
        if button := app._get_widget("load_button"):
            button.configure(fg_color=config.Theme.PRIMARY, text="Load Video")
        for key in ("source_details_label", "simple_source_label"):
            if label := app._get_widget(key):
                label.configure(
                    text="Load a video to see its properties.",
                    text_color=config.Theme.TEXT_SECONDARY,
                )

    app.request_plan_refresh()
    app.request_estimate_refresh()
    app.request_state_refresh()


def handle_set_source_material(app: App, source_material: str) -> None:
    app.source_material_var.set(source_material)
    update_source_slider(app)


def handle_set_metadata_from_dict(app: App, meta: dict[str, str]) -> None:
    app.metadata = dict(meta)
    for field, value in meta.items():
        ref = app.widget_refs.get("meta_entries", {}).get(field)
        entry = app._get_widget(ref) if ref else None
        if entry is not None:
            entry.delete(0, "end")
            entry.insert(0, value)


def handle_set_metadata_from_filename(app: App, parsed: dict[str, str]) -> None:
    for field, value in parsed.items():
        ref = app.widget_refs.get("meta_entries", {}).get(field)
        entry = app._get_widget(ref) if ref else None
        if entry is not None and not entry.get() and value:
            entry.insert(0, value)
            app.metadata[field] = value
    app.request_estimate_refresh()


def handle_set_preview_stills(
    app: App, paths_and_colors: tuple[list[str], dict[str, list[str]]]
) -> None:
    paths, colors = paths_and_colors
    app.preview_stills_paths, app.preview_stills_colors = paths, colors
    if paths:
        app.current_preview_index = 0
        app._last_preview_key = None
        display_preview_image(app, paths[0])
        handle_status_update(app, f"Frame 1 of {len(paths)}")
    else:
        app.current_preview_index = -1
        display_welcome_screen(app)
    update_frame_counter(app)
    app.request_state_refresh()


def handle_update_single_preview(
    app: App, update: tuple[int, str, list[str] | None, float]
) -> None:
    index, path, colors, timestamp = update
    if not 0 <= index < len(app.preview_stills_paths):
        return
    old = app.preview_stills_paths[index]
    app.preview_stills_colors.pop(old, None)
    app.preview_stills_paths[index] = path
    if colors:
        app.preview_stills_colors[path] = colors
    if index == app.current_preview_index:
        # The fresh frame is written over the same file name, so every image
        # cache keyed by path has to be dropped or the old picture is redrawn.
        app._last_preview_key = None
        app._preview_source = None
        app._preview_composed = None
        display_preview_image(app, path)
    update_frame_counter(app)
    handle_status_update(app, f"New frame at {utils._format_timestamp(timestamp)}")
    app.request_state_refresh()


def update_frame_counter(app: App) -> None:
    """Frame position plus the timecode of the frame on screen."""
    label = app._get_widget("frame_counter")
    if label is None:
        return
    count = len(app.preview_stills_paths)
    index = app.current_preview_index
    if count <= 0 or index < 0:
        text = ""
    else:
        text = f"Frame {index + 1} of {count}"
        if index < len(app.preview_stills_timestamps):
            text += f" · {utils._format_timestamp(app.preview_stills_timestamps[index])}"
    if label.cget("text") != text:
        label.configure(text=text)


def handle_update_all_preview_colors(app: App, colors: dict[str, list[str]]) -> None:
    app.preview_stills_colors = colors
    app._preview_composed = None
    app._last_preview_key = None
    if 0 <= app.current_preview_index < len(app.preview_stills_paths):
        display_preview_image(app, app.preview_stills_paths[app.current_preview_index])


# --- Estimates and plan ----------------------------------------------------
def update_estimates_display(
    app: App,
    size_mb: float | None = None,
    seconds: float | None = None,
    bitrate_kbps: float | None = None,
    note: str | None = None,
) -> None:
    labels = app.widget_refs.get("estimates_labels", {})
    size_text = "Est. size  --" if not size_mb else f"Est. size  {_format_size(size_mb)}"
    time_text = (
        f"Est. time  {utils._format_eta(max(seconds, 1.0))}"
        if seconds
        else "Est. time  --:--:--"
    )
    if note:
        rate_text = note
    elif bitrate_kbps:
        rate_text = f"{bitrate_kbps:.0f} kbps"
    else:
        rate_text = "Bitrate  --"

    for key, text in (("size", size_text), ("time", time_text), ("bitrate", rate_text)):
        ref = labels.get(key)
        widget = app._get_widget(ref) if ref else None
        if widget is not None and widget.cget("text") != text:
            widget.configure(text=text)


def update_plan_preview(app: App) -> None:
    """Render the guided plan summary card."""
    label = app._get_widget("plan_label")
    note = app._get_widget("plan_note")
    if label is None or note is None:
        return

    if not app.is_video_loaded:
        label.configure(text="Load a video to build a plan.")
        note.configure(text="")
        return

    facts = app.source_facts()
    plan = gui_tasks.build_guided_plan(app)
    estimate = planner.estimate(plan, facts)
    label.configure(text=planner.describe(plan, facts))
    lines = [
        planner.describe_scaling(plan, facts),
        planner.describe_audio(plan, facts),
        f"About {_format_size(estimate.size_mb)} and {utils._format_eta(estimate.seconds)} "
        f"on this machine.",
    ]
    note.configure(text="\n".join(lines))


def _format_size(size_mb: float) -> str:
    if size_mb <= 0:
        return "unknown"
    if size_mb >= 1024:
        return f"{size_mb / 1024:.2f} GB"
    return f"{size_mb:.0f} MB"


def show_task_complete_summary(
    app: App,
    jobs: int,
    outputs: int,
    stills: int,
    elapsed: float,
    estimated: float,
    output_path: str,
) -> None:
    if not app.winfo_exists():
        return
    details = f"• {outputs} of {jobs} encode(s) written\n• {stills} still frame(s) saved"
    ui_components.CompletionDialog(
        app, "Encode complete", details, output_path, elapsed, estimated
    )


def handle_error_message(app: App, payload: tuple[str, str]) -> None:
    app._show_error(payload[0], payload[1])

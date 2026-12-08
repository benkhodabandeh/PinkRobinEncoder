# gui_tasks.py
"""
Background work: loading a source, building jobs, running the encode batch.

Everything here runs off the UI thread except the job builders, which read Tk
variables and are therefore called from callbacks only.
"""

from __future__ import annotations

import copy
import logging
import os
import time
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app import App

import analysis
import config
import encoding
import gui_panels
import gui_updaters
import planner
import utils
from gui_support import OperationCancelledError

logger = logging.getLogger(__name__)


def _queue(app: App, callback) -> None:
    try:
        app.ui_update_queue.put(callback)
    except Exception as exc:
        logger.debug("Dropping a UI update: %s", exc)


# --- Loading ---------------------------------------------------------------
def load_video_task(app: App) -> None:
    """Probe the source, detect crop, and build the preview strip."""
    filepath = app.input_file_original
    if not filepath:
        return

    _queue(app, lambda: gui_updaters.handle_simple_progress_update(app, 8))
    try:
        info = analysis.get_video_info(filepath)
    except Exception as exc:
        logger.exception("Analysis failed for %s", filepath)
        message = f"Analysis failed: {exc}"
        _queue(app, lambda: gui_updaters.handle_error_message(app, ("File error", message)))
        return

    if not info:
        _queue(
            app,
            lambda: gui_updaters.handle_error_message(
                app,
                ("File error", f"Could not read {os.path.basename(filepath)}."),
            ),
        )
        return
    if app.cancel_requested:
        raise OperationCancelledError("Cancelled after probing.")

    _queue(app, lambda: gui_updaters.handle_simple_progress_update(app, 22))
    try:
        info["auto_crop_string"] = (
            analysis.detect_crop(filepath, info["duration"], info["width"], info["height"])
            or ""
        )
    except Exception as exc:
        logger.warning("Crop detection failed for %s: %s", filepath, exc)
        info["auto_crop_string"] = ""

    if app.cancel_requested:
        raise OperationCancelledError("Cancelled after crop detection.")

    _queue(app, lambda: gui_updaters.handle_simple_progress_update(app, 38))
    try:
        characteristics = analysis.sample_source_characteristics(filepath, info["duration"])
    except Exception as exc:
        logger.warning("Detail sampling failed for %s: %s", filepath, exc)
        characteristics = None
    if characteristics:
        info["characteristics"] = characteristics
        info["source_details_text"] = analysis.get_source_details_text(info)

    if app.cancel_requested:
        raise OperationCancelledError("Cancelled after detail sampling.")

    _queue(app, lambda: gui_updaters.handle_simple_progress_update(app, 44))
    suggested_material = info.get("complexity") or config.DEFAULT_SOURCE_MATERIAL
    try:
        parsed_metadata = utils.parse_filename_for_metadata(filepath)
    except Exception as exc:
        logger.warning("Could not parse metadata from the filename: %s", exc)
        parsed_metadata = {}

    _queue(app, lambda: gui_updaters.handle_set_video_info(app, info))
    _queue(app, lambda: gui_updaters.handle_set_source_material(app, suggested_material))
    _queue(app, lambda: gui_updaters.handle_set_metadata_from_filename(app, parsed_metadata))
    _queue(app, lambda: gui_updaters.handle_simple_progress_update(app, 55))

    timestamps = analysis._get_random_timestamps(info["duration"], config.NUM_PREVIEW_STILLS)
    app.preview_stills_timestamps = timestamps
    stills = analysis.generate_stills_parallel(
        filepath,
        info["duration"],
        config.NUM_PREVIEW_STILLS,
        app.app_temp_dir,
        is_png=False,
        prefix="preview",
        cancel_flag_func=lambda: app.cancel_requested,
        timestamps_to_use=timestamps,
    )
    if app.cancel_requested:
        raise OperationCancelledError("Cancelled during still extraction.")

    _queue(app, lambda: gui_updaters.handle_set_preview_stills(app, (stills, {})))
    _queue(app, lambda: gui_updaters.handle_simple_progress_update(app, 78))

    colors = analysis.analyze_images_in_parallel(stills, lambda: app.cancel_requested)
    if app.cancel_requested:
        raise OperationCancelledError("Cancelled during palette analysis.")

    _queue(app, lambda: gui_updaters.handle_update_all_preview_colors(app, colors))
    _queue(app, lambda: gui_updaters.handle_simple_progress_update(app, 100))
    logger.info("Loaded %s with %d preview frames.", os.path.basename(filepath), len(stills))


def reload_single_preview_task(app: App, index_to_replace: int) -> None:
    """Replace one preview frame with a freshly sampled one."""
    avoid = None
    if index_to_replace < len(app.preview_stills_timestamps):
        avoid = app.preview_stills_timestamps[index_to_replace]
    result = analysis.generate_single_still(
        app.input_file_original,
        app.input_file_info["duration"],
        index_to_replace,
        app.app_temp_dir,
        avoid=avoid,
    )
    if not result:
        _queue(app, lambda: gui_updaters.handle_status_update(app, "Could not grab a new frame."))
        return
    new_path, timestamp = result
    if index_to_replace < len(app.preview_stills_timestamps):
        app.preview_stills_timestamps[index_to_replace] = timestamp
    colors = analysis.analyze_image_colors(new_path, config.NUM_PALETTE_COLORS)
    _queue(
        app,
        lambda: gui_updaters.handle_update_single_preview(
            app, (index_to_replace, new_path, colors, timestamp)
        ),
    )


# --- Job construction (UI thread) -----------------------------------------
def read_ui_metadata(app: App) -> dict[str, str]:
    """Read metadata straight from the entry widgets, the source of truth."""
    values: dict[str, str] = {}
    for field, entry_ref in app.widget_refs.get("meta_entries", {}).items():
        if entry := app._get_widget(entry_ref):
            values[field] = entry.get()
    return values


def target_size_mb(app: App) -> float:
    try:
        return float(str(app.target_mb_var.get()).strip())
    except (TypeError, ValueError):
        return 0.0


def guided_answers(app: App) -> dict[str, str]:
    return {
        "quality": gui_panels.quality_key(app),
        "speed": gui_panels.speed_key(app),
        "resolution": gui_panels.resolution_key(app),
        "target_mode": gui_panels.target_mode_key(app),
        "codec": gui_panels.codec_key(app),
    }


def build_guided_plan(app: App) -> planner.Plan:
    answers = guided_answers(app)
    return planner.build_guided_plan(
        app.source_facts(),
        quality=answers["quality"],
        speed=answers["speed"],
        resolution=answers["resolution"],
        target_mode=answers["target_mode"],
        target_mb=target_size_mb(app),
        codec_preference=gui_panels.codec_key(app),
    )


def target_dimensions(app: App) -> tuple[int, int]:
    facts = app.source_facts()
    return planner.output_dimensions(facts, gui_panels.resolution_key(app))


def create_job_from_current_state(app: App) -> dict[str, Any] | None:
    """Capture the current workspace as a queueable job."""
    if not app.is_video_loaded:
        return None

    job: dict[str, Any] = {
        "job_id": str(uuid.uuid4()),
        "mode": app.mode,
        "input_file": app.input_file_original,
        "input_file_info": copy.deepcopy(app.input_file_info),
        "destination_path": app.destination_path,
        "metadata": read_ui_metadata(app),
        "crop_mode": app.crop_mode_var.get(),
        "custom_crop_string": app.custom_crop_var.get()
        if app.crop_mode_var.get() == "Custom"
        else "",
        "is_downmix_enabled": app.is_downmix_enabled.get(),
        "is_stills_enabled": app.is_stills_enabled.get(),
        "target_mb_val": app.target_mb_var.get(),
        "source_material": app.source_material_var.get(),
        "quality_level": app.quality_level_var.get(),
        "resolution": gui_panels.resolution_key(app),
    }

    if app.mode == "simple":
        plan = build_guided_plan(app)
        job["plan"] = plan.to_dict()
        job["output_name"] = "Auto"
        job["guided"] = {
            **guided_answers(app),
            "quality_label": app.simple_quality_var.get(),
            "speed_label": app.simple_speed_var.get(),
            "resolution_label": app.resolution_var.get(),
            "target_label": app.target_mode_var.get(),
        }
        return job

    presets = (
        app.selected_standard_presets
        | app.selected_workflow_presets
        | app.selected_fast_presets
    )
    if not presets:
        return None
    job["selected_standard_presets"] = set(app.selected_standard_presets)
    job["selected_fast_presets"] = set(app.selected_fast_presets)
    job["selected_workflow_presets"] = set(app.selected_workflow_presets)
    return job


def _expand_jobs(jobs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Expand preset jobs into one encode per preset; guided jobs pass through."""
    encodes: list[dict[str, Any]] = []
    for job in jobs:
        if job.get("plan"):
            encodes.append(job)
            continue
        preset_ids = (
            list(job.get("selected_standard_presets", ()))
            + list(job.get("selected_workflow_presets", ()))
            + list(job.get("selected_fast_presets", ()))
        )
        for preset_id in preset_ids:
            child = copy.deepcopy(job)
            child["preset_id"] = preset_id
            encodes.append(child)
    return encodes


# --- Encoding --------------------------------------------------------------
def run_development_batch_task(app: App, jobs: list[dict[str, Any]]) -> None:
    """Encode every queued job, reporting one continuous progress figure."""
    if not jobs:
        logger.warning("Encode batch started with no jobs.")
        return

    start_time = time.monotonic()
    history = utils.read_perf_log()
    encodes = _expand_jobs(jobs)

    planned: list[dict[str, Any]] = []
    for job in encodes:
        try:
            plan, facts, output_name = encoding.resolve(job)
        except ValueError as exc:
            logger.error("Skipping a job: %s", exc)
            continue
        job["plan"] = plan.to_dict()
        job["output_name"] = output_name
        job["estimated_time"] = planner.estimate(plan, facts, history).seconds
        planned.append(job)

    if not planned:
        _queue(
            app,
            lambda: gui_updaters.handle_error_message(
                app, ("Nothing to encode", "No job could be resolved. Check the log.")
            ),
        )
        return

    total_estimated = sum(job["estimated_time"] for job in planned)
    completed_estimate = 0.0
    # Remaining time is derived from a noisy ratio; smooth it so the ETA
    # counts down instead of flickering between neighbouring values.
    eta_state: dict[str, float | None] = {"seconds": None}
    outputs = 0
    stills_saved = 0
    output_folder: str | None = None
    stills_pending: dict[str, Any] | None = None

    for index, job in enumerate(planned):
        if app.cancel_requested:
            raise OperationCancelledError("Batch cancelled.")

        job_started = time.monotonic()
        title = (job.get("metadata") or {}).get("title") or os.path.basename(
            job.get("input_file", "Job")
        )
        app.current_encoding_job_description = f"Job {index + 1}/{len(planned)}: {title}"

        destination = job.get("destination_path") or os.path.dirname(job["input_file"])
        folder, _ = utils.generate_output_path(destination, job.get("metadata") or {}, ".mp4")
        if not folder:
            raise RuntimeError(f"Could not create an output folder for {title!r}.")
        output_folder = output_folder or folder

        job["job_num_str"] = f"{index + 1}/{len(planned)}"
        job["temp_dir"] = app.app_temp_dir

        def progress(
            data: dict[str, Any],
            _index: int = index,
            _job: dict = job,
            _started: float = job_started,
            _completed: float = completed_estimate,
        ) -> None:
            job_fraction = data.get("overall_progress", 0.0) / 100.0
            data["overall_progress"] = (_index + job_fraction) / len(planned) * 100.0
            elapsed_this = time.monotonic() - _started
            remaining_this = (
                elapsed_this / job_fraction - elapsed_this
                if job_fraction > 0.02
                else _job["estimated_time"] - elapsed_this
            )
            remaining_future = total_estimated - _completed - _job["estimated_time"]
            remaining_total = max(0.0, remaining_this + remaining_future)
            previous = eta_state["seconds"]
            eta_state["seconds"] = (
                remaining_total
                if previous is None
                else previous * 0.75 + remaining_total * 0.25
            )
            data["total_eta_str"] = utils._format_eta(max(0.0, eta_state["seconds"] or 0.0))
            _queue(
                app,
                lambda payload=data: gui_updaters.handle_encoding_progress_update(app, payload),
            )

        success, elapsed = encoding.run_job(
            job, progress, app.process_holder, lambda: app.cancel_requested
        )
        completed_estimate += job["estimated_time"]
        if not success:
            if app.cancel_requested:
                raise OperationCancelledError("Encode cancelled.")
            raise RuntimeError(
                f"Encoding failed for {title!r} ({job.get('output_name', 'job')}). "
                "The log has the FFmpeg output."
            )

        outputs += 1
        if job.get("is_stills_enabled") and stills_pending is None:
            stills_pending = job
        utils.write_perf_log(
            {
                "timestamp": datetime.now().isoformat(),
                "preset_id": job["plan"]["key"],
                "encoder_preset": job["plan"]["encoder_preset"],
                "pixels": job["plan"]["target_width"] * job["plan"]["target_height"],
                "duration": job["input_file_info"]["duration"],
                "elapsed_time": elapsed,
                "time_per_second": elapsed / max(job["input_file_info"]["duration"], 0.001),
            }
        )

    # Stills are a deliverable, not a dependency: extracting them after the
    # encode keeps the encoder's first frame immediate.
    if stills_pending is not None and not app.cancel_requested:
        stills_saved = _generate_final_stills(app, stills_pending)

    total_elapsed = time.monotonic() - start_time
    if not app.cancel_requested and output_folder:
        _queue(
            app,
            lambda: gui_updaters.show_task_complete_summary(
                app,
                len(planned),
                outputs,
                stills_saved,
                total_elapsed,
                total_estimated,
                output_folder,
            ),
        )


def _generate_final_stills(app: App, job: dict[str, Any]) -> int:
    """Write full-resolution PNG stills at the preview timestamps."""
    timestamps = app.preview_stills_timestamps
    if not timestamps:
        logger.warning("No preview timestamps recorded; skipping final stills.")
        return 0

    destination = job.get("destination_path") or os.path.dirname(job["input_file"])
    folder, _ = utils.generate_output_path(destination, job.get("metadata") or {}, ".mp4")
    if not folder:
        return 0
    stills_folder = utils.generate_stills_path(folder, job.get("metadata") or {})
    os.makedirs(stills_folder, exist_ok=True)

    metadata = job.get("metadata") or {}
    parts = [
        utils.sanitize_filename_component(metadata.get("title"), True, "Video"),
        utils.sanitize_filename_component(metadata.get("artist"), True, ""),
        metadata.get("year", ""),
        "Stills",
    ]
    base_name = utils.sanitize_filename_component(
        " ".join(part for part in parts if part), True, "Final_Stills"
    )

    stills = analysis.generate_stills_parallel(
        job["input_file"],
        job["input_file_info"]["duration"],
        len(timestamps),
        stills_folder,
        is_png=True,
        prefix="final",
        cancel_flag_func=lambda: app.cancel_requested,
        output_filename_base=base_name,
        timestamps_to_use=timestamps,
    )
    return len(stills)


# --- Auxiliary tasks -------------------------------------------------------
def mux_task(app: App, video_file: str, audio_file: str, output_file: str) -> None:
    ffmpeg_path = utils.get_ffmpeg_path()
    if not ffmpeg_path:
        _queue(
            app,
            lambda: gui_updaters.handle_error_message(app, ("Muxing", "FFmpeg is missing.")),
        )
        return
    cmd = [
        ffmpeg_path,
        "-y",
        "-hide_banner",
        "-i",
        video_file,
        "-i",
        audio_file,
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c",
        "copy",
        "-movflags",
        "+faststart",
        output_file,
    ]
    return_code, _, stderr = utils.run_process(
        cmd,
        process_description="Muxing",
        process_holder=app.process_holder,
        cancel_flag_func=lambda: app.cancel_requested,
    )
    if app.cancel_requested:
        return
    if return_code == 0:
        _queue(app, lambda: app._show_info("Muxing complete", f"Written to:\n{output_file}"))
    else:
        _queue(
            app,
            lambda: gui_updaters.handle_error_message(
                app, ("Muxing failed", stderr.strip() or "FFmpeg returned an error.")
            ),
        )


def audio_only_task(app: App, input_file: str, output_file: str) -> None:
    ffmpeg_path = utils.get_ffmpeg_path()
    if not ffmpeg_path:
        _queue(app, lambda: gui_updaters.handle_error_message(app, ("Audio", "FFmpeg is missing.")))
        return
    cmd = [
        ffmpeg_path,
        "-y",
        "-hide_banner",
        "-i",
        input_file,
        "-vn",
        "-c:a",
        config.AUDIO_CODEC,
        "-vbr",
        "5",
        "-ar",
        str(config.AUDIO_SAMPLE_RATE),
        output_file,
    ]
    return_code, _, stderr = utils.run_process(
        cmd,
        process_description="Audio encoding",
        process_holder=app.process_holder,
        cancel_flag_func=lambda: app.cancel_requested,
    )
    if app.cancel_requested:
        return
    if return_code == 0:
        _queue(app, lambda: app._show_info("Audio encoded", f"Written to:\n{output_file}"))
    else:
        _queue(
            app,
            lambda: gui_updaters.handle_error_message(
                app, ("Audio encoding failed", stderr.strip() or "FFmpeg returned an error.")
            ),
        )

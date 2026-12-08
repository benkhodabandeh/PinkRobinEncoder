# encoding.py
"""
FFmpeg command construction and execution.

The module is deliberately stateless: ``run_job`` resolves a job into a
:class:`planner.Plan`, builds the filter graph and the argument list, then runs
the encode. Nothing is analysed or probed here, so the first FFmpeg frame
arrives as soon as the command is built.
"""

from __future__ import annotations

import logging
import os
import subprocess
import time
from collections.abc import Callable
from typing import Any

import config
import planner
import utils
import validators
from gui_support import OperationCancelledError

logger = logging.getLogger(__name__)


# --- Filter graph ----------------------------------------------------------
def _crop_filter(job: dict[str, Any], facts: planner.SourceFacts) -> str:
    """Return a validated ``crop`` filter for the job, or an empty string."""
    mode = str(job.get("crop_mode", "None"))
    if mode == "None" or not facts.width or not facts.height:
        return ""

    raw = ""
    if mode == "Custom":
        raw = str(job.get("custom_crop_string", ""))
    elif mode == "Auto-Detect":
        raw = str((job.get("input_file_info") or {}).get("auto_crop_string", ""))
    if raw:
        clean, error = validators.validate_crop_string(raw)
        if error or not clean:
            if error:
                logger.warning("Ignoring crop %r: %s", raw, error)
            return ""
        width, height, x, y = (int(part) for part in clean.split(":"))
        width = min(width, facts.width)
        height = min(height, facts.height)
        x = min(x, facts.width - width)
        y = min(y, facts.height - height)
        return f"crop={width}:{height}:{x}:{y}"

    if mode in ("Custom", "Auto-Detect"):
        return ""
    crop, _, _ = utils.get_aspect_ratio_crop_filter(facts.width, facts.height, mode)
    return crop


def build_filter_chain(
    job: dict[str, Any], plan: planner.Plan, facts: planner.SourceFacts
) -> tuple[str, int, int]:
    """Build the video filter graph and the delivered frame size.

    Order matters and is fixed here: crop, then denoise (while the frame still
    carries full detail), then a single Lanczos rescale, then sharpening (after
    the rescale, where it can restore edge contrast without amplifying noise),
    then the delivery pixel format.
    """
    filters: list[str] = []
    out_w, out_h = facts.width, facts.height

    crop = _crop_filter(job, facts)
    if crop:
        filters.append(crop)
        width, height, _, _ = (int(part) for part in crop.removeprefix("crop=").split(":"))
        out_w, out_h = width, height

    if plan.denoise:
        filters.append(plan.denoise)

    if plan.scales and (plan.target_width, plan.target_height) != (out_w, out_h):
        filters.append(
            f"scale={plan.target_width}:{plan.target_height}:flags={config.SCALE_FLAGS}"
        )
        filters.append("setsar=1")
        out_w, out_h = plan.target_width, plan.target_height

    if plan.sharpen:
        filters.append(plan.sharpen)

    if plan.pix_fmt:
        filters.append(f"format={plan.pix_fmt}")

    return ",".join(filters), out_w, out_h


def build_audio_chain(plan: planner.Plan, facts: planner.SourceFacts) -> str:
    """Build the audio filter graph.

    Multi-channel sources are normalised to 5.1 before the explicit BS.775
    downmix, so the result is identical whether the source is 5.1, 6.1 or 7.1.
    The downmix coefficients carry 3 dB of headroom, which keeps a hot cinema
    mix from clipping the AAC encoder.
    """
    if not facts.has_audio:
        return ""

    filters: list[str] = []
    target_channels = plan.audio_channels or facts.channels

    if target_channels == 2 and facts.channels > 2:
        filters.append(f"aformat=channel_layouts={config.SURROUND_LAYOUT}")
        filters.append(config.SURROUND_TO_STEREO_PAN)
    elif target_channels == 2 and facts.channels == 1:
        filters.append("aformat=channel_layouts=stereo")

    if facts.sample_rate and facts.sample_rate != config.AUDIO_SAMPLE_RATE:
        filters.append(config.AUDIO_RESAMPLE_FILTER)

    return ",".join(filters)


def _audio_bitrate_kbps(plan: planner.Plan, facts: planner.SourceFacts) -> int:
    """Keep multi-channel tracks above the stereo bitrate floor."""
    channels = plan.audio_channels or facts.channels
    if channels <= 2:
        return plan.audio_bitrate_kbps
    return max(plan.audio_bitrate_kbps, 384 if channels <= 6 else 512)


# --- Command construction --------------------------------------------------
def _params_string(plan: planner.Plan, extra: dict[str, str]) -> str:
    params = dict(plan.params)
    params.update(extra)
    return ":".join(f"{key}={value}" for key, value in sorted(params.items()))


def build_command(
    job: dict[str, Any],
    plan: planner.Plan,
    facts: planner.SourceFacts,
    pass_num: int,
    total_passes: int,
    video_filter: str,
    audio_filter: str,
    passlog: str = "",
) -> list[str]:
    """Assemble the complete FFmpeg argument list for one pass."""
    is_final = pass_num == total_passes
    cmd: list[str] = [
        utils.get_ffmpeg_path() or config.FFMPEG_EXE,
        "-y",
        "-hide_banner",
        "-nostats",
        "-loglevel",
        "warning",
        "-i",
        job["input_file"],
        "-map",
        "0:v:0",
    ]
    if facts.has_audio:
        cmd.extend(["-map", "0:a:0"])
    cmd.extend(["-sn", "-dn"])

    cmd.extend(["-c:v", plan.video_codec, "-preset", plan.encoder_preset])
    if plan.profile:
        cmd.extend(["-profile:v", plan.profile])
    if plan.tune:
        cmd.extend(["-tune", plan.tune])
    if plan.pix_fmt:
        cmd.extend(["-pix_fmt", plan.pix_fmt])

    extra_params: dict[str, str] = {}
    if plan.rate_control == "crf":
        cmd.extend(["-crf", str(plan.crf)])
    else:
        bitrate = int(plan.bitrate_kbps or 0)
        cmd.extend(["-b:v", f"{bitrate}k"])
        maxrate = int(bitrate * 1.2)
        bufsize = maxrate * 2
        if plan.is_hevc:
            extra_params["vbv-maxrate"] = str(maxrate)
            extra_params["vbv-bufsize"] = str(bufsize)
        else:
            cmd.extend(["-maxrate", f"{maxrate}k", "-bufsize", f"{bufsize}k"])

    if total_passes > 1:
        if plan.is_hevc:
            extra_params["pass"] = str(pass_num)
            extra_params["stats"] = passlog
        else:
            cmd.extend(["-pass", str(pass_num), "-passlogfile", passlog])

    param_string = _params_string(plan, extra_params)
    if param_string:
        cmd.extend(["-x265-params" if plan.is_hevc else "-x264-params", param_string])

    if video_filter:
        cmd.extend(["-vf", video_filter])

    if is_final and facts.has_audio:
        cmd.extend(
            [
                "-c:a",
                config.AUDIO_CODEC,
                "-b:a",
                f"{_audio_bitrate_kbps(plan, facts)}k",
                "-ar",
                str(config.AUDIO_SAMPLE_RATE),
            ]
        )
        if plan.audio_channels:
            cmd.extend(["-ac", str(plan.audio_channels)])
        if audio_filter:
            cmd.extend(["-af", audio_filter])
    else:
        cmd.append("-an")

    if is_final:
        cmd.extend(["-map_metadata", "-1", "-map_chapters", "-1"])
        for key, value in (job.get("metadata") or {}).items():
            if value and validators.validate_metadata_key(key):
                cmd.extend(["-metadata", f"{key}={value}"])
        if plan.container == ".mp4":
            cmd.extend(["-movflags", "+faststart"])
            if plan.is_hevc:
                cmd.extend(["-tag:v", config.MP4_HEVC_TAG])
        cmd.append(job["output_file"])
    else:
        cmd.extend(["-f", "null", os.devnull])

    return cmd


# --- Execution -------------------------------------------------------------
def resolve(job: dict[str, Any]) -> tuple[planner.Plan, planner.SourceFacts, str]:
    """Resolve a job into its plan, source facts and output name."""
    facts = planner.SourceFacts.from_info(job.get("input_file_info"))
    if stored := job.get("plan"):
        plan = planner.Plan.from_dict(stored)
        return plan, facts, str(job.get("output_name") or "Auto")

    preset_id = str(job.get("preset_id", ""))
    preset = (
        config.STANDARD_PRESETS.get(preset_id)
        or config.WORKFLOW_PRESETS.get(preset_id)
        or config.FAST_PRESETS.get(preset_id)
    )
    if not preset:
        raise ValueError(f"Unknown preset {preset_id!r}")

    target_mb = 0.0
    if preset_id == "THE_JOB":
        clean_mb, _ = validators.validate_target_mb(
            job.get("target_mb_val"), float(preset.get("default_target_mb", 199))
        )
        target_mb = clean_mb
    plan = planner.plan_from_preset(
        preset_id,
        preset,
        facts,
        quality_level=str(job.get("quality_level", config.Quality.DEFAULT_LEVEL)),
        resolution=str(job.get("resolution", config.DEFAULT_EXPORT_RESOLUTION)),
        target_mb=target_mb,
        source_material=str(job.get("source_material", config.DEFAULT_SOURCE_MATERIAL)),
    )
    return plan, facts, str(preset.get("output_name", preset_id))


def _cleanup_passlog(temp_dir: str, base_name: str) -> None:
    if not temp_dir or not os.path.isdir(temp_dir):
        return
    for entry in os.listdir(temp_dir):
        if entry.startswith(base_name):
            try:
                os.remove(os.path.join(temp_dir, entry))
            except OSError as exc:
                logger.warning("Could not remove pass log %s: %s", entry, exc)


def run_job(
    job: dict[str, Any],
    progress_callback: Callable[[dict[str, Any]], None],
    process_holder: list[subprocess.Popen],
    cancel_flag_func: Callable[[], bool],
) -> tuple[bool, float]:
    """Encode one job. Returns ``(success, elapsed_seconds)``."""
    try:
        plan, facts, output_name = resolve(job)
    except ValueError as exc:
        logger.error("Cannot start job: %s", exc)
        return False, 0.0

    job["plan"] = plan.to_dict()
    job["output_name"] = output_name
    job["job_description_short"] = output_name

    video_filter, out_w, out_h = build_filter_chain(job, plan, facts)
    audio_filter = build_audio_chain(plan, facts)

    output_dir = job.get("destination_path") or os.path.dirname(job["input_file"])
    meta = dict(job.get("metadata") or {})
    meta["output_name"] = output_name
    meta["resolution_name"] = utils.get_resolution_name(out_w, out_h)
    folder, output_file = utils.generate_output_path(output_dir, meta, plan.container)
    if not folder or not output_file:
        logger.error("Could not build an output path in %s", output_dir)
        return False, 0.0
    job["output_file"] = output_file

    total_passes = 2 if plan.two_pass else 1
    logger.info(
        "Job %s | %s | %s | %dx%d | %s",
        output_name,
        planner.describe(plan, facts),
        "2-pass" if plan.two_pass else "1-pass",
        out_w,
        out_h,
        os.path.basename(output_file),
    )
    if video_filter:
        logger.info("Video filters: %s", video_filter)
    if audio_filter:
        logger.info("Audio filters: %s", audio_filter)

    temp_dir = str(job.get("temp_dir") or "")
    passlog_name = f"{config.PASSLOG_FILENAME_BASE}_{job.get('job_id', 'job')}"
    start_time = time.monotonic()

    for pass_num in range(1, total_passes + 1):
        if cancel_flag_func():
            raise OperationCancelledError(f"Cancelled before pass {pass_num}.")

        pass_suffix = f" (Pass {pass_num}/{total_passes})" if total_passes > 1 else ""
        description = f"({job.get('job_num_str', '')}) {output_name}{pass_suffix}"
        cmd = build_command(
            job,
            plan,
            facts,
            pass_num,
            total_passes,
            video_filter,
            audio_filter,
            passlog=passlog_name,
        )

        def _pass_progress(
            data: dict[str, Any],
            _pass: int = pass_num,
            _desc: str = description,
        ) -> None:
            base = (100.0 / total_passes) * (_pass - 1)
            span = 100.0 / total_passes
            try:
                current = float(data.get("progress", 0.0))
            except (TypeError, ValueError):
                current = 0.0
            data["overall_progress"] = base + current * span / 100.0
            data["job_description"] = _desc
            progress_callback(data)

        # x265 parses its own colon-separated options, so a Windows drive colon
        # in a stats path is unescapable. Run two-pass HEVC from the session
        # temp folder and hand x265 a bare filename.
        run_cwd = temp_dir if (plan.two_pass and plan.is_hevc and temp_dir) else None
        logger.info("Starting: %s", description)
        try:
            return_code, _, stderr = utils.run_process(
                cmd=cmd,
                duration=facts.duration,
                total_frames=int((job.get("input_file_info") or {}).get("nb_frames", 0)),
                progress_callback=_pass_progress,
                process_description=description,
                process_holder=process_holder,
                cancel_flag_func=cancel_flag_func,
                cwd=run_cwd,
            )
        except Exception:
            logger.exception("Process execution failed for %s", description)
            return False, 0.0

        if return_code != 0:
            if cancel_flag_func():
                raise OperationCancelledError(f"Cancelled during pass {pass_num}.")
            logger.error("Job %r failed on pass %d: %s", description, pass_num, stderr.strip())
            return False, 0.0
        logger.info("Completed: %s", description)

    if total_passes > 1:
        _cleanup_passlog(temp_dir, passlog_name)

    elapsed = time.monotonic() - start_time
    logger.info("Finished %s in %.1fs", output_name, elapsed)
    return True, elapsed

# analysis.py
"""
Media analysis for Pink Robin Encoder: probing, crop detection, still
extraction and colour palette extraction.

Every function here is side-effect free apart from writing the still files it
is asked to write, which keeps the background tasks easy to reason about.
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
import math
import os
import random
import re
import subprocess
from collections.abc import Callable
from typing import Any, cast

from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageStat
from PIL import __version__ as PILLOW_VERSION

import config
import planner
import utils

logger = logging.getLogger(__name__)
logger.debug("Pillow %s ready: palette and still features enabled.", PILLOW_VERSION)


# --- Info formatting -------------------------------------------------------
def _get_chroma_subsampling(pix_fmt: str) -> str:
    if not pix_fmt or not isinstance(pix_fmt, str):
        return "N/A"
    pix_fmt_l = pix_fmt.lower()
    if "444" in pix_fmt_l:
        return "4:4:4"
    if "422" in pix_fmt_l:
        return "4:2:2"
    if "420" in pix_fmt_l:
        return "4:2:0"
    if "411" in pix_fmt_l:
        return "4:1:1"
    if "gray" in pix_fmt_l or "mono" in pix_fmt_l:
        return "Grayscale"
    return "Unknown"


def _get_audio_bit_depth(sample_fmt: str) -> str:
    if not sample_fmt or not isinstance(sample_fmt, str):
        return "N/A"
    if match := re.search(r"s(\d+)", sample_fmt):
        return f"{match.group(1)}-bit"
    if "flt" in sample_fmt:
        return "32-bit float"
    if "dbl" in sample_fmt:
        return "64-bit float"
    return ""


def _get_video_bit_depth(video_stream: dict[str, Any]) -> int:
    if (bps := video_stream.get("bits_per_raw_sample")) and str(bps).isdigit():
        return int(bps)
    pix_fmt = video_stream.get("pix_fmt", "").lower()
    if any(token in pix_fmt for token in ("10", "p10", "xv30")):
        return 10
    if any(token in pix_fmt for token in ("12", "p12", "xv36")):
        return 12
    if any(token in pix_fmt for token in ("16", "p16")):
        return 16
    return 8


def get_source_details_text(info: dict[str, Any]) -> str:
    if not info:
        return "No video loaded."
    video = info.get("video_stream", {}) or {}
    audio = info.get("audio_stream", {}) or {}
    codec = video.get("codec_name", "n/a").upper()
    pix_fmt = video.get("pix_fmt", "")
    transfer = str(video.get("color_transfer", ""))
    hdr_markers = ("pq", "hlg", "smpte2084", "smpte2086", "arib-std-b67")
    dynamic_range = "HDR" if any(marker in transfer for marker in hdr_markers) else "SDR"
    video_part = (
        f"{codec} / {_get_chroma_subsampling(pix_fmt)} / "
        f"{_get_video_bit_depth(video)}-bit ({dynamic_range})"
    )

    audio_part = "No Audio"
    if audio:
        channels = int(audio.get("channels", 0) or 0)
        sample_rate = int(audio.get("sample_rate", 0) or 0)
        layout = str(audio.get("channel_layout") or f"{channels}ch").title()
        rate = f"{sample_rate / 1000:.1f}kHz".replace(".0", "") if sample_rate else "N/A"
        audio_part = f"{audio.get('codec_name', 'n/a').upper()} / {rate} / {layout}"
    lines = [f"Video: {video_part}", f"Audio: {audio_part}"]
    characteristics = info.get("characteristics") or {}
    if characteristics:
        detail = float(characteristics.get("detail", 0.0))
        motion = float(characteristics.get("motion", 0.0))
        lines.append(
            f"Detail: {_describe_detail(detail)} {detail:.1f} · "
            f"Motion: {_describe_motion(motion)} {motion:.1f}"
        )
    return "\n".join(lines)


def _describe_detail(value: float) -> str:
    if value < 4.0:
        return "Flat"
    if value < 7.0:
        return "Soft"
    if value < 11.0:
        return "Detailed"
    return "Very detailed"


def _describe_motion(value: float) -> str:
    if value < 0.5:
        return "Static"
    if value < 2.0:
        return "Low"
    if value < 6.0:
        return "Moving"
    return "Fast"


# --- Source characteristics ------------------------------------------------
# Genre cannot be inferred from a handful of frames, but how much spatial
# detail and how much motion a source carries can be measured directly, and
# that is what decides how many bits an encode will need.
CHARACTERISTIC_SAMPLE_POINTS = 8
CHARACTERISTIC_SAMPLE_SIZE = (320, 180)


def _sample_gray_pairs(filepath: str, duration: float) -> list[tuple[bytes, bytes]]:
    """Two adjacent low-resolution grey frames from each sampled point."""
    width, height = CHARACTERISTIC_SAMPLE_SIZE
    frame_bytes = width * height
    duration = duration if duration > 0 else 1.0

    def grab(index: int) -> tuple[bytes, bytes] | None:
        timestamp = duration * (index + 0.5) / CHARACTERISTIC_SAMPLE_POINTS
        command = [
            utils.get_ffmpeg_path(),
            "-v", "error",
            "-ss", f"{timestamp:.3f}",
            "-i", filepath,
            "-frames:v", "2",
            "-vf", f"scale={width}:{height}:flags=area,format=gray",
            "-f", "rawvideo",
            "-",
        ]
        try:
            result = subprocess.run(  # noqa: S603 - fixed binary and argument list
                command, capture_output=True, timeout=45
            )
        except (OSError, subprocess.SubprocessError) as exc:
            logger.warning("Detail sample at %.2fs failed: %s", timestamp, exc)
            return None
        data = result.stdout
        if len(data) < frame_bytes * 2:
            return None
        return data[:frame_bytes], data[frame_bytes : frame_bytes * 2]

    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        return [pair for pair in pool.map(grab, range(CHARACTERISTIC_SAMPLE_POINTS)) if pair]


def sample_source_characteristics(
    filepath: str, duration: float
) -> dict[str, float] | None:
    """Measure spatial detail and motion from frames spread across the file.

    Detail is the mean edge energy of a 320x180 grey copy of each frame and
    motion the mean difference between two adjacent frames at the same point,
    both in grey levels (0-255). The reference values are recorded in
    docs/TUNING.md.
    """
    pairs = _sample_gray_pairs(filepath, duration)
    if not pairs:
        return None
    size = CHARACTERISTIC_SAMPLE_SIZE
    detail_total = 0.0
    motion_total = 0.0
    for first, second in pairs:
        current = Image.frombytes("L", size, first)
        following = Image.frombytes("L", size, second)
        detail_total += ImageStat.Stat(current.filter(ImageFilter.FIND_EDGES)).mean[0]
        motion_total += ImageStat.Stat(ImageChops.difference(current, following)).mean[0]
    count = len(pairs)
    return {
        "detail": round(detail_total / count, 1),
        "motion": round(motion_total / count, 1),
    }


# --- Probing ---------------------------------------------------------------
def get_video_info(filepath: str) -> dict[str, Any] | None:
    """Read the container and first video/audio stream with ffprobe."""
    probe_path = utils.get_ffprobe_path()
    if not probe_path:
        logger.error("ffprobe was not found next to the application.")
        return None
    cmd = [
        probe_path,
        "-v",
        "error",
        "-show_format",
        "-show_streams",
        "-print_format",
        "json",
        filepath,
    ]
    logger.info("Probing %s", os.path.basename(filepath))
    return_code, stdout, stderr = utils.run_quick_process(cmd, "FFprobe")
    if return_code != 0:
        logger.error(
            "ffprobe failed for %s (exit %s): %s",
            os.path.basename(filepath),
            return_code,
            stderr.strip(),
        )
        return None

    try:
        data = json.loads(stdout)
    except json.JSONDecodeError as exc:
        logger.error("ffprobe returned invalid JSON: %s", exc)
        return None

    streams = data.get("streams", [])
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    if not video_stream:
        logger.error("No video stream in %s", os.path.basename(filepath))
        return None

    width = int(video_stream.get("width", 0) or 0)
    height = int(video_stream.get("height", 0) or 0)
    duration = utils._parse_time_to_seconds(
        data.get("format", {}).get("duration")
    ) or utils._parse_time_to_seconds(video_stream.get("duration"))
    nb_frames = int(video_stream.get("nb_frames", 0) or 0)
    num, _, den = str(video_stream.get("r_frame_rate", "0/1")).partition("/")
    frame_rate = float(num) / float(den) if float(den or 0) > 0 else 0.0
    if nb_frames <= 0 and duration > 0 and frame_rate > 0:
        nb_frames = math.ceil(duration * frame_rate)

    if any(value <= 0 for value in (width, height, duration, frame_rate)):
        logger.error("Video parameters are unusable in %s", os.path.basename(filepath))
        return None

    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    info: dict[str, Any] = {
        "duration": duration,
        "width": width,
        "height": height,
        "nb_frames": nb_frames,
        "bit_rate": int(data.get("format", {}).get("bit_rate", 0) or 0),
        "frame_rate": frame_rate,
        "has_audio": bool(audio_stream),
        "video_stream": video_stream,
        "audio_stream": audio_stream,
    }
    info["source_details_text"] = get_source_details_text(info)
    info["complexity"] = planner.SourceFacts.from_info(info).complexity
    logger.info(
        "Video info: %.2fs, %dx%d, %d frames, %.3f fps",
        duration,
        width,
        height,
        nb_frames,
        frame_rate,
    )
    return info


# --- Crop detection --------------------------------------------------------
def detect_crop(
    filepath: str,
    duration: float,
    source_w: int,
    source_h: int,
    detect_duration: int = config.CROP_DETECT_DURATION,
) -> str | None:
    """Sample the head of the file and return the most stable letterbox crop."""
    ffmpeg_path = utils.get_ffmpeg_path()
    if not ffmpeg_path:
        return None
    analyze_time = min(duration - 0.1, float(detect_duration))
    if analyze_time <= 0:
        logger.warning("Video is too short for crop detection.")
        return ""
    cmd = [
        ffmpeg_path,
        "-nostdin",
        "-hide_banner",
        "-i",
        filepath,
        "-t",
        f"{analyze_time:.3f}",
        "-an",
        "-vf",
        "cropdetect",
        "-f",
        "null",
        os.devnull,
    ]
    logger.info("Detecting letterbox crop for %s", os.path.basename(filepath))
    return_code, _, stderr = utils.run_quick_process(cmd, "Crop detection")
    if return_code != 0:
        logger.error("Crop detection failed for %s", os.path.basename(filepath))
        return None

    crop_counts: dict[str, int] = {}
    for line in stderr.splitlines():
        if match := re.search(r"crop=(\d+:\d+:\d+:\d+)", line):
            crop_counts[match.group(1)] = crop_counts.get(match.group(1), 0) + 1
    if not crop_counts:
        logger.info("No letterbox bars detected.")
        return ""

    best = max(crop_counts, key=lambda key: crop_counts[key])
    width, height, _, _ = (int(part) for part in best.split(":"))
    if width == source_w and height == source_h:
        logger.info("Detected crop matches the frame size; no crop needed.")
        return ""
    logger.info("Stable crop detected: crop=%s", best)
    return f"crop={best}"


def analyze_source_complexity(info: dict[str, Any]) -> str:
    """Suggest a source material class from the source's bits per pixel."""
    facts = planner.SourceFacts.from_info(info)
    if not (facts.pixels and facts.fps and facts.bitrate):
        logger.warning("Source complexity is unknown; assuming 'modern'.")
        return config.DEFAULT_SOURCE_MATERIAL
    suggestion = facts.complexity
    logger.info(
        "Source complexity %.4f bpp -> %r", facts.bits_per_pixel, suggestion
    )
    return suggestion


# --- Stills ----------------------------------------------------------------
def _get_random_timestamps(duration: float, num_stills: int) -> list[float]:
    if num_stills <= 0:
        return []
    if duration <= 1.0:
        return [duration / 2.0]
    margin = min(1.0, duration * 0.05)
    min_time, max_time = margin, duration - margin
    if max_time <= min_time:
        min_time, max_time = 0.1, max(duration - 0.1, 0.1)
    timestamps: set[float] = set()
    for _ in range(num_stills * 30):
        if len(timestamps) >= num_stills:
            break
        # Decorative sampling only; no security decision depends on this.
        timestamps.add(random.uniform(min_time, max_time))  # noqa: S311
    return sorted(timestamps)


def _extract_still(
    input_filepath: str, timestamp: float, output_filepath: str, is_png: bool
) -> bool:
    ffmpeg_path = utils.get_ffmpeg_path()
    if not ffmpeg_path:
        return False
    try:
        os.makedirs(os.path.dirname(output_filepath), exist_ok=True)
    except OSError as exc:
        logger.error("Cannot create %r: %s", os.path.dirname(output_filepath), exc)
        return False

    cmd = [
        ffmpeg_path,
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{timestamp:.6f}",
        "-i",
        input_filepath,
        "-frames:v",
        "1",
        "-an",
        "-sn",
        "-threads",
        "1",
    ]
    if is_png:
        cmd.extend(["-c:v", "png"])
    else:
        cmd.extend(
            [
                "-vf",
                f"scale=min(iw\\,{config.PREVIEW_STILL_MAX_EDGE}):-2:flags={config.SCALE_FLAGS}",
                "-c:v",
                "mjpeg",
                "-q:v",
                str(config.PREVIEW_STILL_QUALITY),
                "-pix_fmt",
                "yuvj420p",
            ]
        )
    cmd.extend(["-y", output_filepath])

    return_code, _, _ = utils.run_quick_process(cmd, "Still extraction")
    return (
        return_code == 0
        and os.path.exists(output_filepath)
        and os.path.getsize(output_filepath) > 100
    )


def _still_workers(count: int) -> int:
    return max(1, min(count, 8, max(2, (os.cpu_count() or 4) // 2)))


def generate_stills_parallel(
    input_filepath: str,
    duration: float,
    num_stills: int,
    output_dir: str,
    is_png: bool,
    prefix: str,
    cancel_flag_func: Callable[[], bool],
    output_filename_base: str | None = None,
    timestamps_to_use: list[float] | None = None,
) -> list[str]:
    """Extract stills concurrently, preserving the requested order."""
    timestamps = (
        timestamps_to_use
        if timestamps_to_use is not None
        else _get_random_timestamps(duration, num_stills)
    )
    if not timestamps:
        logger.error("No timestamps available for still extraction.")
        return []

    extension = config.FINAL_STILL_EXTENSION if is_png else config.PREVIEW_STILL_EXTENSION
    results: list[str | None] = [None] * len(timestamps)
    logger.info("Extracting %d %s stills...", len(timestamps), prefix)

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=_still_workers(len(timestamps))
    ) as executor:
        futures: dict[concurrent.futures.Future, tuple[int, str]] = {}
        for index, timestamp in enumerate(timestamps):
            if cancel_flag_func():
                break
            filename = (
                f"{output_filename_base}_{index + 1:02d}{extension}"
                if output_filename_base
                else f"{prefix}_still_{index:02d}{extension}"
            )
            output_path = os.path.join(output_dir, filename)
            futures[executor.submit(
                _extract_still, input_filepath, timestamp, output_path, is_png
            )] = (index, output_path)

        for future in concurrent.futures.as_completed(futures):
            if cancel_flag_func():
                break
            index, path = futures[future]
            try:
                if future.result():
                    results[index] = path
            except Exception as exc:
                logger.error("Still %r failed: %s", os.path.basename(path), exc)

    successful = [path for path in results if path]
    logger.info("Extracted %d/%d stills.", len(successful), len(timestamps))
    return successful


def generate_single_still(
    input_filepath: str,
    duration: float,
    index_to_replace: int,
    output_dir: str,
    avoid: float | None = None,
) -> tuple[str, float] | None:
    """Replace one preview still with a fresh frame.

    ``avoid`` is the timestamp currently on screen; the new frame is drawn at
    least a twelfth of the running time away from it, so asking for a new frame
    cannot hand back the picture the user is already looking at.
    """
    timestamps = _get_random_timestamps(duration, 1)
    if not timestamps:
        return None
    timestamp = timestamps[0]
    if avoid is not None and duration > 0:
        minimum_gap = max(2.0, duration / 12.0)
        for _ in range(8):
            if abs(timestamp - avoid) >= minimum_gap:
                break
            timestamps = _get_random_timestamps(duration, 1)
            if not timestamps:
                break
            timestamp = timestamps[0]
    output_path = os.path.join(
        output_dir,
        f"preview_still_{index_to_replace:02d}{config.PREVIEW_STILL_EXTENSION}",
    )
    if _extract_still(input_filepath, timestamp, output_path, is_png=False):
        return output_path, timestamp
    return None


# --- Palette ---------------------------------------------------------------
def analyze_image_colors(image_path: str, num_colors: int) -> list[str] | None:
    """Return the dominant colours of an image as hex strings."""
    if not os.path.exists(image_path):
        return None
    try:
        with Image.open(image_path) as image:
            rgb = image.convert("RGB")
            rgb.thumbnail((200, 200), Image.Resampling.LANCZOS)
            quantized = rgb.quantize(colors=num_colors, method=Image.Quantize.FASTOCTREE)
            palette, counts = quantized.getpalette(), quantized.getcolors()
            if not counts or not palette:
                return None
            counts.sort(reverse=True, key=lambda item: item[0])
            colors: list[str] = []
            for _, color_index in counts[:num_colors]:
                offset = cast(int, color_index) * 3
                channels = [int(value) for value in palette[offset : offset + 3]]
                if len(channels) != 3:
                    return None
                colors.append("#{:02x}{:02x}{:02x}".format(*channels))
            return colors
    except Exception as exc:
        logger.error("Colour analysis failed for %r: %s", image_path, exc)
        return None


def analyze_images_in_parallel(
    image_paths: list[str], cancel_flag_func: Callable[[], bool]
) -> dict[str, list[str]]:
    colors_map: dict[str, list[str]] = {}
    if not image_paths:
        return colors_map
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=_still_workers(len(image_paths))
    ) as executor:
        futures = {
            executor.submit(analyze_image_colors, path, config.NUM_PALETTE_COLORS): path
            for path in image_paths
        }
        for future in concurrent.futures.as_completed(futures):
            if cancel_flag_func():
                break
            path = futures[future]
            try:
                if colors := future.result():
                    colors_map[path] = colors
            except Exception as exc:
                logger.error("Colour analysis failed for %r: %s", path, exc)
    return colors_map


def add_palette_to_still(image_or_path: Any, colors: list[str]) -> Image.Image | None:
    """Return a copy of the image with a palette strip appended."""
    if not colors:
        return None
    try:
        image = (
            Image.open(image_or_path)
            if isinstance(image_or_path, str)
            else image_or_path
        )
        rgb = image.convert("RGB")
        width, height = rgb.size
        palette_height = max(10, int(height * config.PALETTE_HEIGHT_RATIO))
        strip = Image.new("RGB", (width, palette_height))
        draw = ImageDraw.Draw(strip)
        block = width / len(colors)
        for index, color in enumerate(colors):
            draw.rectangle(
                [index * block, 0, (index + 1) * block, palette_height],
                fill=color,
                outline=color,
            )
        combined = Image.new("RGB", (width, height + palette_height))
        combined.paste(rgb, (0, 0))
        combined.paste(strip, (0, height))
        return combined
    except Exception as exc:
        logger.error("Could not add the palette strip: %s", exc, exc_info=True)
        return None

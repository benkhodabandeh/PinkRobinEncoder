# utils.py
"""
Shared helpers for Pink Robin Encoder: resource discovery, settings, output
naming, subprocess execution with progress reporting, and small formatting
utilities. Nothing here knows about the GUI.
"""

from __future__ import annotations

import json
import logging
import os
import platform
import queue
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

import config

logger = logging.getLogger(__name__)

# --- Paths and settings ----------------------------------------------------
_EXE_CACHE: dict[str, str | None] = {}

# Keys FFmpeg emits in its `-progress` stream. Only these are read from stdout,
# so an unrelated `key=value` line can never corrupt the snapshot.
_PROGRESS_KEYS = frozenset(
    {
        "frame",
        "fps",
        "bitrate",
        "total_size",
        "out_time_us",
        "out_time_ms",
        "out_time",
        "dup_frames",
        "drop_frames",
        "speed",
        "progress",
    }
)


def find_resource_path(resource_name: str) -> str | None:
    """Locate a bundled resource next to the app, never on the system PATH."""
    search_paths: list[str] = []

    for base in filter(
        None,
        [getattr(sys, "_MEIPASS", None), getattr(sys, "_MEIPASSPKG", None)],
    ):
        search_paths.append(os.path.join(base, "bin", resource_name))
        search_paths.append(os.path.join(base, resource_name))

    for anchor in (sys.executable, sys.argv[0], __file__):
        try:
            folder = os.path.dirname(os.path.abspath(anchor))
        except Exception:  # noqa: S112 - a missing anchor is simply skipped
            logger.debug("Skipping unusable resource anchor %r", anchor)
            continue
        search_paths.append(os.path.join(folder, "bin", resource_name))
        search_paths.append(os.path.join(folder, resource_name))

    try:
        project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        search_paths.append(os.path.join(project_root, "bin", resource_name))
        search_paths.append(os.path.join(project_root, "src", resource_name))
        search_paths.append(os.path.join(project_root, resource_name))
    except Exception:
        logger.debug("Project-root resource lookup unavailable.")

    for path in search_paths:
        if os.path.exists(path):
            logger.info("Resolved resource %r -> %s", resource_name, path)
            return os.path.normpath(path)

    logger.warning(
        "Resource %r not found in %d candidate paths", resource_name, len(search_paths)
    )
    return None


def get_executable_path(exe_base_name: str) -> str | None:
    """Return the bundled executable path, searching at most once per name."""
    exe_name = config.get_platform_exe_name(exe_base_name)
    if exe_name in _EXE_CACHE:
        return _EXE_CACHE[exe_name]
    found = find_resource_path(exe_name)
    _EXE_CACHE[exe_name] = found
    return found


def get_ffmpeg_path() -> str | None:
    return get_executable_path(config.FFMPEG_EXE_BASE)


def get_ffprobe_path() -> str | None:
    return get_executable_path(config.FFPROBE_EXE_BASE)


_ENCODER_PIXEL_FORMATS: dict[str, frozenset[str]] = {}


def encoder_pixel_formats(codec: str) -> frozenset[str]:
    """Pixel formats an encoder supports, read from FFmpeg once per process."""
    cached = _ENCODER_PIXEL_FORMATS.get(codec)
    if cached is not None:
        return cached
    formats: frozenset[str] = frozenset()
    path = get_ffmpeg_path()
    if path:
        try:
            proc = subprocess.run(  # noqa: S603 - fixed binary, no shell
                [path, "-hide_banner", "-h", f"encoder={codec}"],
                capture_output=True,
                text=True,
                timeout=15,
                **_popen_kwargs(),
            )
            for line in proc.stdout.splitlines():
                if "Supported pixel formats" in line:
                    formats = frozenset(line.split(":", 1)[1].split())
                    break
        except Exception:
            logger.debug("Could not read pixel formats for %s", codec, exc_info=True)
    _ENCODER_PIXEL_FORMATS[codec] = formats
    logger.info("Encoder %s pixel formats: %s", codec, " ".join(sorted(formats)) or "unknown")
    return formats


def supports_ten_bit_hevc() -> bool:
    """True when this FFmpeg build's libx265 can actually encode 10-bit."""
    return "yuv420p10le" in encoder_pixel_formats("libx265")


def get_app_settings_path() -> str:
    folder = os.path.join(os.path.expanduser("~"), "Documents", config.LOG_FOLDER_NAME)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, config.APP_SETTINGS_FILENAME)


def load_app_settings() -> dict[str, Any]:
    path = get_app_settings_path()
    try:
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                return json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("Could not read settings at %s: %s", path, exc)
    return {}


def save_app_settings(settings: dict[str, Any]) -> None:
    path = get_app_settings_path()
    try:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(settings, handle, indent=4)
    except OSError as exc:
        logger.error("Could not write settings to %s: %s", path, exc)


def open_path(path: str) -> bool:
    """Reveal a file or folder in the platform file manager."""
    if not path or not os.path.exists(path):
        return False
    try:
        if platform.system() == "Windows":
            os.startfile(os.path.realpath(path))  # noqa: S606
        elif platform.system() == "Darwin":
            subprocess.Popen(["open", path])  # noqa: S603, S607
        else:
            subprocess.Popen(["xdg-open", path])  # noqa: S603, S607
        return True
    except OSError as exc:
        logger.error("Could not open %s: %s", path, exc)
        return False


# --- Naming ----------------------------------------------------------------
def sanitize_filename_component(
    name: str | None, allow_spaces: bool = True, fallback: str = "Untitled"
) -> str:
    """Strip characters that Windows forbids in file and folder names."""
    if not name or not isinstance(name, str):
        return fallback
    sanitized = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name.strip())
    sanitized = re.sub(r"[\s_]+", " " if allow_spaces else "_", sanitized)
    return sanitized.strip() or fallback


def generate_output_path(
    base_dir: str, meta: dict[str, str], container: str
) -> tuple[str | None, str | None]:
    """Return ``(folder, video_path)`` for a job, creating the folder."""
    try:
        title = sanitize_filename_component(meta.get("title"), True, "Video")
        artist = sanitize_filename_component(meta.get("artist"), True, "")
        year = meta.get("year", "")
        studio = meta.get("studio") or ""

        folder_parts = [part for part in (title, artist, year, studio) if part]
        folder_name = sanitize_filename_component(" ".join(folder_parts), True, "Output")
        output_folder = os.path.join(base_dir, folder_name)

        file_parts = [part for part in (title, artist, year) if part]
        base_name = " ".join(file_parts)
        details = [
            part
            for part in (meta.get("resolution_name"), meta.get("output_name"))
            if part
        ]
        if details:
            base_name += " - " + " - ".join(details)
        filename = sanitize_filename_component(base_name, True, "Output_Video")

        os.makedirs(output_folder, exist_ok=True)
        return output_folder, os.path.join(output_folder, filename + container)
    except (OSError, TypeError) as exc:
        logger.error("Failed to build an output path under %r: %s", base_dir, exc)
        return None, None


def generate_stills_path(base_dir: str, meta: dict[str, str]) -> str:
    title = sanitize_filename_component(meta.get("title"), True, "Video")
    artist = sanitize_filename_component(meta.get("artist"), True, "")
    year = meta.get("year", "")
    parts = [part for part in (title, artist, year) if part]
    parts.append("Stills")
    folder = sanitize_filename_component(" ".join(parts), True, "Stills")
    return os.path.join(base_dir, folder)


def get_resolution_name(width: int, height: int) -> str:
    if not width or not height:
        return ""
    if width >= 3800:
        return "UHD"
    if width >= 1900:
        return "FHD"
    if width >= 1200:
        return "HD"
    return f"{height}p"


def parse_filename_for_metadata(filepath: str) -> dict[str, str]:
    """Guess a title and year from a release-style filename."""
    if not filepath:
        return {"title": "", "year": ""}
    filename = os.path.splitext(os.path.basename(filepath))[0]
    meta = {"title": "", "year": ""}
    year_match = re.search(r"[.(_\s](\d{4})[.)_\s]?", filename)
    title_candidate = filename
    if year_match:
        year = int(year_match.group(1))
        if 1880 < year <= datetime.now().year + 5:
            meta["year"] = str(year)
            title_candidate = filename[: year_match.start()]
    tags = (
        r"(?i)[\s._-](1080p|720p|2160p|4k|uhd|fhd|hd|bluray|web-dl|webrip"
        r"|x264|x265|h265|hevc|aac|dts|ac3|5\.1|7\.1)[\s._-]"
    )
    title_candidate = re.sub(tags, " ", title_candidate)
    title = " ".join(title_candidate.replace(".", " ").replace("_", " ").split())
    meta["title"] = title.strip() or "Untitled"
    return meta


# --- Formatting ------------------------------------------------------------
def _format_timestamp(seconds: float) -> str:
    """Second-precision clock used for frame positions."""
    seconds = max(0, int(seconds))
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _format_eta(seconds: float) -> str:
    if not isinstance(seconds, (int, float)) or seconds < 0:
        return "--:--:--"
    minutes, sec = divmod(int(seconds), 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{sec:02d}"


def _parse_time_to_seconds(time_str: Any | None) -> float:
    if not time_str:
        return 0.0
    try:
        if isinstance(time_str, str) and ":" in time_str:
            parts = time_str.split(":")
            if len(parts) == 3:
                return int(parts[0]) * 3600 + int(parts[1]) * 60 + float(parts[2])
        return float(time_str)
    except (ValueError, IndexError, TypeError):
        return 0.0


def _format_bytes(size_bytes: int) -> str:
    if size_bytes is None or size_bytes < 0:
        return "N/A"
    if size_bytes == 0:
        return "0 B"
    labels = {0: "B", 1: "KB", 2: "MB", 3: "GB", 4: "TB"}
    size, index = float(size_bytes), 0
    while size >= 1024 and index < len(labels) - 1:
        size /= 1024
        index += 1
    return f"{size:.1f} {labels[index]}"


# --- Geometry --------------------------------------------------------------
def get_aspect_ratio_crop_filter(
    source_w: int, source_h: int, aspect_ratio_str: str
) -> tuple[str, int, int]:
    """Centre-crop a frame to a target aspect ratio."""
    try:
        target_ar = float(aspect_ratio_str.split(" ")[0])
    except (ValueError, IndexError):
        return "", source_w, source_h
    if source_w <= 0 or source_h <= 0 or target_ar <= 0:
        return "", source_w, source_h
    source_ar = source_w / source_h
    if abs(source_ar - target_ar) < 0.01:
        return "", source_w, source_h
    if source_ar > target_ar:
        new_w = int(source_h * target_ar)
        new_h, crop_x, crop_y = source_h, (source_w - new_w) // 2, 0
    else:
        new_w, new_h = source_w, int(source_w / target_ar)
        crop_x, crop_y = 0, (source_h - new_h) // 2
    return f"crop={new_w}:{new_h}:{crop_x}:{crop_y}", new_w, new_h


# --- Process execution -----------------------------------------------------
def _popen_kwargs(new_process_group: bool = False) -> dict[str, Any]:
    """Hide the console window and optionally isolate the process group."""
    if platform.system() != "Windows":
        return {}
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE
    flags = subprocess.CREATE_NO_WINDOW
    if new_process_group:
        flags |= subprocess.CREATE_NEW_PROCESS_GROUP
    return {"startupinfo": startupinfo, "creationflags": flags}


def terminate_process(process: Any, description: str = "process", grace: float = 1.0) -> None:
    """Stop an FFmpeg process gracefully, escalating to kill if it ignores us."""
    if not process or process.poll() is not None:
        return
    pid = getattr(process, "pid", "unknown")
    logger.info("Cancelling %s (PID %s)", description, pid)
    try:
        if platform.system() == "Windows":
            try:
                process.send_signal(signal.CTRL_BREAK_EVENT)
            except Exception:
                process.terminate()
        else:
            process.terminate()
        try:
            process.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            logger.warning("%s ignored the graceful stop; killing", description)
        if process.poll() is None:
            process.kill()
            process.wait(timeout=grace)
    except Exception:
        logger.exception("Failed to stop %s (PID %s)", description, pid)


def run_quick_process(cmd: list[str], process_description: str) -> tuple[int, str, str]:
    """Run a short FFmpeg/FFprobe call and capture its output."""
    logger.debug("Running %s: %s", process_description, " ".join(shlex.quote(c) for c in cmd))
    try:
        completed = subprocess.run(  # noqa: S603 - fixed argument list, no shell
            cmd,
            capture_output=True,
            text=True,
            check=False,
            encoding="utf-8",
            errors="replace",
            **_popen_kwargs(),
        )
        return completed.returncode, completed.stdout, completed.stderr
    except FileNotFoundError:
        logger.error("%s failed: %r not found", process_description, cmd[0])
        return -1, "", f"Error: command {cmd[0]!r} not found."
    except Exception as exc:
        logger.error("Unexpected error in %s: %s", process_description, exc, exc_info=True)
        return -1, "", f"Python exception: {exc}"


def run_process(
    cmd: list[str],
    duration: float | None = None,
    total_frames: int | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    process_description: str = "FFmpeg",
    process_holder: list[subprocess.Popen] | None = None,
    cancel_flag_func: Callable[[], bool] | None = None,
    cwd: str | None = None,
) -> tuple[int, str, str]:
    """Run FFmpeg, streaming ``-progress`` output to ``progress_callback``."""
    logger.info("Running (%s): %s", process_description, " ".join(shlex.quote(c) for c in cmd))
    progress_cmd = cmd if "-progress" in cmd else cmd[:1] + ["-progress", "pipe:1"] + cmd[1:]

    start_time = time.monotonic()
    # FFmpeg writes structured `-progress` data to stdout and human-readable
    # stats (which also contain `key=value` fragments) to stderr. They must be
    # parsed separately, or a stats line clobbers the progress dictionary.
    progress_queue: queue.Queue[str | None] = queue.Queue()
    stderr_queue: queue.Queue[str | None] = queue.Queue()
    process: subprocess.Popen[str] | None = None

    def pump(stream, target: queue.Queue) -> None:
        try:
            for line in iter(stream.readline, ""):
                target.put(line)
        except (OSError, ValueError):
            pass
        finally:
            if stream and not stream.closed:
                stream.close()
            target.put(None)

    try:
        process = subprocess.Popen(  # noqa: S603 - fixed argument list, no shell
            progress_cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            cwd=cwd,
            **_popen_kwargs(new_process_group=True),
        )
        if process_holder is not None:
            process_holder.append(process)

        threads = [
            threading.Thread(target=pump, args=(process.stdout, progress_queue), daemon=True),
            threading.Thread(target=pump, args=(process.stderr, stderr_queue), daemon=True),
        ]
        for thread in threads:
            thread.start()

        stderr_lines: list[str] = []
        progress_data: dict[str, str] = {}
        last_update = 0.0
        progress_done = stderr_done = False
        cancelled = False

        while not (progress_done and stderr_done):
            if cancel_flag_func and cancel_flag_func() and process.poll() is None:
                terminate_process(process, process_description)
                cancelled = True
                break

            received = False
            while True:
                try:
                    line = stderr_queue.get_nowait()
                except queue.Empty:
                    break
                received = True
                if line is None:
                    stderr_done = True
                elif line.strip():
                    stderr_lines.append(line)

            while True:
                try:
                    line = progress_queue.get_nowait()
                except queue.Empty:
                    break
                received = True
                if line is None:
                    progress_done = True
                    continue
                key, _, value = line.strip().partition("=")
                if key in _PROGRESS_KEYS and value and value.upper() != "N/A":
                    progress_data[key] = value

            now = time.monotonic()
            if progress_callback and now - last_update > config.FFMPEG_PROGRESS_INTERVAL_SEC:
                last_update = now
                progress_callback(
                    _progress_snapshot(
                        progress_data, duration, total_frames, now - start_time
                    )
                )
            if not received:
                time.sleep(0.01)

        for thread in threads:
            thread.join(timeout=1.0)
        while not progress_queue.empty():
            leftover = progress_queue.get_nowait()
            if leftover is None:
                continue
            key, _, value = leftover.strip().partition("=")
            if key in _PROGRESS_KEYS and value and value.upper() != "N/A":
                progress_data[key] = value
        while not stderr_queue.empty():
            leftover = stderr_queue.get_nowait()
            if leftover:
                stderr_lines.append(leftover)

        try:
            return_code = process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            return_code = process.wait()

        stderr_text = "".join(stderr_lines)
        if cancelled:
            logger.info("%s cancelled", process_description)
        elif return_code != 0:
            logger.error(
                "%s exited with %d: %s", process_description, return_code, stderr_text.strip()
            )
        return return_code, "", stderr_text
    except Exception:
        logger.exception("Unexpected error while running %s", process_description)
        raise
    finally:
        if process and process.poll() is None:
            try:
                process.kill()
                process.wait(timeout=5)
            except Exception:
                logger.debug("Cleanup kill raced process exit.")
        if process_holder is not None and process in process_holder:
            try:
                process_holder.remove(process)
            except ValueError:
                pass


def _progress_snapshot(
    progress_data: dict[str, str],
    duration: float | None,
    total_frames: int | None,
    elapsed: float,
) -> dict[str, Any]:
    """Translate FFmpeg's key=value progress stream into UI-ready values."""
    try:
        frame = int(progress_data.get("frame", 0))
    except (ValueError, TypeError):
        frame = 0

    out_time_s = _parse_out_time(progress_data)
    duration = float(duration or 0.0)
    total_frames = int(total_frames or 0)

    # Media time is the stable signal: frame counts come from a probe that can
    # disagree with what the encoder actually delivers (VFR, filters, drops).
    if duration > 0 and out_time_s > 0:
        percent = min(100.0, (out_time_s / duration) * 100.0)
    elif total_frames > 0 and frame > 0:
        percent = min(100.0, (frame / total_frames) * 100.0)
    else:
        percent = 0.0

    if total_frames > 0 and frame > 0:
        progress_text = f"{frame}/{total_frames} ({percent:.1f}%)"
    elif percent > 0:
        progress_text = f"{percent:.1f}%"
    else:
        progress_text = "..."

    try:
        speed = float(progress_data.get("speed", "0.0x").replace("x", ""))
    except (ValueError, TypeError):
        speed = 0.0

    eta = (duration - out_time_s) / speed if speed > 0 and duration and out_time_s > 0 else 0

    return {
        "progress": percent,
        "progress_text": progress_text,
        "eta_str": _format_eta(eta),
        "speed": f"{speed:.2f}x",
        "overall_progress": percent,
        "elapsed_str": _format_eta(elapsed),
    }


def _parse_out_time(progress_data: dict[str, str]) -> float:
    """Media time so far, from microseconds when available."""
    raw_us = progress_data.get("out_time_us") or progress_data.get("out_time_ms")
    if raw_us:
        try:
            return max(0.0, int(raw_us) / 1_000_000.0)
        except (ValueError, TypeError):
            pass
    return max(0.0, _parse_time_to_seconds(progress_data.get("out_time")))


# --- Session temp folder ---------------------------------------------------
def create_temp_directory() -> str | None:
    try:
        base = os.path.join(tempfile.gettempdir(), config.TEMP_DIR_BASE)
        session = f"session_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{os.urandom(4).hex()}"
        path = os.path.join(base, session)
        os.makedirs(path, exist_ok=True)
        logger.info("Session temp folder: %s", path)
        return path
    except OSError as exc:
        logger.critical("Could not create a temp folder: %s", exc, exc_info=True)
        return None


def cleanup_temp_directory(temp_dir: str | None) -> None:
    if temp_dir and os.path.isdir(temp_dir):
        logger.info("Removing session temp folder: %s", temp_dir)
        shutil.rmtree(temp_dir, ignore_errors=True)


# --- Update check ----------------------------------------------------------
def check_for_updates(current_version: str, settings: dict[str, Any]) -> dict[str, Any] | None:
    """Query the GitHub release feed at most once a week."""
    from packaging.version import InvalidVersion, parse

    now = datetime.now()
    last_check = settings.get("update_last_check", "2000-01-01")
    try:
        if now - datetime.fromisoformat(last_check) < timedelta(days=7):
            logger.info("Skipping update check: checked less than 7 days ago.")
            return None
    except (ValueError, TypeError):
        logger.debug("Stored update timestamp was unreadable; checking now.")
    settings["update_last_check"] = now.isoformat()

    if not config.UPDATE_URL.startswith("https://"):
        logger.warning("Refusing update check: update URL is not https.")
        save_app_settings(settings)
        return None

    try:
        request = urllib.request.Request(  # noqa: S310 - constant https URL
            config.UPDATE_URL,
            headers={"User-Agent": f"{config.APP_NAME}/{current_version}"},
        )
        # Constant https URL above; no user input reaches the scheme.
        with urllib.request.urlopen(request, timeout=5) as response:  # noqa: S310  # nosec B310
            if response.status != 200:
                logger.warning("Update check returned HTTP %s", response.status)
                return None
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        logger.warning("Update check failed: %s", exc.reason)
        return None
    except Exception as exc:
        logger.warning("Unexpected error during update check: %s", exc)
        return None
    finally:
        save_app_settings(settings)

    latest = str(data.get("tag_name", "")).lstrip("vV")
    if not latest:
        return None
    try:
        is_newer = parse(latest) > parse(current_version)
    except InvalidVersion:
        logger.warning("Could not compare versions %r and %r", latest, current_version)
        return None
    if not is_newer or latest == settings.get("update_skipped_version", ""):
        logger.info("Application is current (latest is %s).", latest)
        return None
    data["latest_version"] = latest
    data["download_url"] = data.get("html_url", "")
    logger.info("Update available: %s", latest)
    return data


# --- Performance history ---------------------------------------------------
def get_perf_log_path() -> str:
    folder = os.path.join(os.path.expanduser("~"), "Documents", config.LOG_FOLDER_NAME)
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, config.PERFORMANCE_LOG_FILENAME)


def read_perf_log() -> list[dict[str, Any]]:
    path = get_perf_log_path()
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as handle:
            records = json.load(handle)
        return records if isinstance(records, list) else []
    except (OSError, json.JSONDecodeError):
        return []


def write_perf_log(perf_data: dict[str, Any]) -> None:
    records = read_perf_log()
    records.append(perf_data)
    records = records[-100:]
    try:
        with open(get_perf_log_path(), "w", encoding="utf-8") as handle:
            json.dump(records, handle, indent=4)
    except OSError as exc:
        logger.error("Could not write the performance log: %s", exc)

# config.py
"""
Static configuration for Pink Robin Encoder.

Everything that describes *what* the encoder can produce lives here: identity,
theme tokens, resolution targets, the guided-mode intent tables, and the
advanced preset catalogue. Runtime decisions live in ``planner.py``; FFmpeg
command construction lives in ``encoding.py``.
"""

import logging

# --- Application information ---
APP_NAME = "Pink Robin Encoder"
APP_VERSION = "2.0.0b1"          # PEP 440 form, used for update comparison
APP_VERSION_LABEL = "v2.0 Beta"  # shown in the UI and in release archives
COPYRIGHT_TEXT = "Designed by Benyamin Khodabandeh © 2018 - 2026"
UPDATE_URL = "https://api.github.com/repos/benkhodabandeh/PinkRobinEncoder/releases/latest"


# --- Quality ladder (advanced presets) ---
class Quality:
    """Three-step quality ladder shared by every CRF preset."""

    LEVELS = ["Lean", "Standard", "Prime Cut"]
    DEFAULT_LEVEL = "Standard"


# --- Guided-mode intent tables -------------------------------------------------
# A guided job is fully described by four answers: how good the result must be,
# how much time the encoder may spend, which resolution to deliver, and whether
# the user wants a size target. These tables turn those answers into encoder
# settings; ``planner.py`` combines them with the measured source facts.
QUALITY_INTENTS = {
    "archive": {
        "label": "Archive",
        "hint": "Visually lossless master. Largest files, safest for re-grading.",
        "x264_crf": 16,
        "x265_crf": 17,
        # An 8-bit libx265 loses ~0.25 VMAF per CRF step against the 10-bit
        # build, which is enough to miss the archive target; measured 96.96 at
        # CRF 17, 97.2 at CRF 16. Other intents already clear their target.
        "x265_crf_8bit": 16,
        "target_vmaf": 97.0,
        "audio_kbps": 256,
        "sharpen": 0.0,
        "denoise": "",
    },
    "high": {
        "label": "High",
        "hint": "Reference-grade delivery. Differences are hard to spot.",
        "x264_crf": 18,
        "x265_crf": 20,
        "target_vmaf": 96.0,
        "audio_kbps": 256,
        "sharpen": 0.15,
        "denoise": "",
    },
    "balanced": {
        "label": "Balanced",
        "hint": "The everyday choice: clean picture, sensible file size.",
        "x264_crf": 21,
        "x265_crf": 23,
        "target_vmaf": 95.0,
        "audio_kbps": 192,
        "sharpen": 0.2,
        "denoise": "",
    },
    "compact": {
        "label": "Compact",
        "hint": "Small files for sharing. Fine detail is traded for size.",
        "x264_crf": 24,
        "x265_crf": 27,
        "target_vmaf": 92.0,
        "audio_kbps": 160,
        "sharpen": 0.25,
        "denoise": "hqdn3d=1.5:1.0:4:3",
    },
}
DEFAULT_QUALITY_INTENT = "high"

SPEED_BUDGETS = {
    "unlimited": {
        "label": "No limit",
        "hint": "Maximum compression efficiency. A feature can take hours.",
        "x264_preset": "veryslow",
        "x265_preset": "slower",
        "x264_crf_delta": 0,
        "x265_crf_delta": 0,
    },
    "balanced": {
        "label": "Balanced",
        "hint": "Strong quality per bit at a practical speed.",
        "x264_preset": "slow",
        "x265_preset": "slow",
        "x264_crf_delta": 0,
        "x265_crf_delta": 0,
    },
    "fast": {
        "label": "Fast",
        # Measured: x265's fast presets give up 2-3.5 VMAF at equal CRF, while
        # x264's give up 0.2. The CRF delta buys that quality back for ~20%
        # more bits, which is the right trade for a speed budget.
        "hint": "Quick turnaround. Spends a little more size to hold quality.",
        "x264_preset": "fast",
        "x265_preset": "medium",
        "x264_crf_delta": 0,
        "x265_crf_delta": -2,
    },
}
DEFAULT_SPEED_BUDGET = "balanced"


# --- Motion ---------------------------------------------------------------
# One step of the footer's breathing status line while a task prepares.
STATUS_PULSE_MS = 420

# Progress easing: the bar chases FFmpeg's reported position instead of
# snapping to it, so the motion stays continuous between progress blocks.
PROGRESS_FRAME_MS = 33
PROGRESS_EASE = 0.30
PROGRESS_MIN_STEP = 0.06


# --- Measured tuning tables ------------------------------------------------
# Every number below comes from VMAF sweeps over two full-quality 1080p
# references (a CG feature excerpt and a high-detail underwater clip).
# docs/TUNING.md holds the tables and the method.
#
# CRF is not a quality scale across resolutions: at the same CRF a 720p
# encode loses ~0.9 VMAF and a 4K encode gains ~1.3-2.2, because the encoder
# gets fewer (or more) pixels to spread its error budget over. These offsets
# hold an intent's VMAF target steady at every delivery size.
CRF_HEIGHT_OFFSETS = {
    "libx264": {720: -2, 1080: 0, 1440: 0, 2160: 2},
    "libx265": {720: 0, 1080: 0, 1440: 0, 2160: 2},
}

# Two-pass bitrate presets are anchored at 1080p and scaled to the delivery
# size. The exponent is the measured bitrate ratio at equal quality between
# 1080p and 4K: x264 needed 3.1x for 4x the pixels, x265 2.4x.
ABR_RESOLUTION_EXPONENT = {"libx264": 0.80, "libx265": 0.70}

# A fixed bitrate is not a fixed quality: the detailed reference needed
# 1.6-2.7x the bits of the film excerpt to reach the same VMAF. Scale a
# preset's nominal bitrate by the source class measured at import.
ABR_COMPLEXITY_FACTOR = {"clean": 0.75, "modern": 1.0, "film": 1.7, "animation": 0.85}

# Export resolution choices, in the order they appear in the UI.
EXPORT_RESOLUTIONS = {
    "source": {"label": "Source", "width": 0, "height": 0},
    "720p": {"label": "720p", "width": 1280, "height": 720},
    "1080p": {"label": "1080p", "width": 1920, "height": 1080},
    "2160p": {"label": "4K", "width": 3840, "height": 2160},
}
DEFAULT_EXPORT_RESOLUTION = "source"

TARGET_MODES = {
    "quality": {
        "label": "Auto quality",
        "hint": "Constant quality; the file size follows the picture.",
    },
    "size": {
        "label": "Target size",
        "hint": "Two-pass encode that lands on the size you ask for.",
    },
}
DEFAULT_TARGET_MODE = "quality"

# The codec is a delivery decision (player support, upload target), not only a
# technical one, so guided mode exposes it alongside quality and size.
CODEC_PREFERENCES = {
    "auto": {
        "label": "Auto",
        "hint": "H.265 when it pays off, H.264 everywhere else.",
    },
    "h264": {
        "label": "H.264",
        "hint": "Plays on anything, encodes faster, larger files.",
    },
    "h265": {
        "label": "H.265",
        "hint": "About half the size at the same quality. Slower to encode.",
    },
}
DEFAULT_CODEC_PREFERENCE = "auto"


# --- Identity and links ----------------------------------------------------
AUTHOR_NAME = "Benyamin Khodabandeh"
PROJECT_URL = "https://github.com/benkhodabandeh/PinkRobinEncoder"
LICENSE_URL = f"{PROJECT_URL}/blob/main/LICENSE"


# --- UI theme --------------------------------------------------------------
class Theme:
    """Dark, low-glare palette with a single pink accent."""

    PRIMARY = "#FF4B91"
    PRIMARY_HOVER = "#FF2E7E"
    PRIMARY_SOFT = "#3A1B2B"
    PRIMARY_TEXT_DISABLED = "#5E2237"
    SECONDARY = "#3C4A61"
    SECONDARY_HOVER = "#4B5B75"

    BACKGROUND = "#0A0E17"
    SURFACE = "#131C2E"
    SURFACE_LIGHT = "#1C2740"
    BORDER = "#26334C"

    TEXT_PRIMARY = "#E8EDF5"
    TEXT_SECONDARY = "#93A3BF"
    TEXT_ON_PRIMARY = "#0A0E17"

    ERROR = "#FF6B8A"
    WARNING = "#F2C14E"
    SUCCESS = "#6BCB77"

    FONT_FAMILY = "Segoe UI"
    FONT_H1 = (FONT_FAMILY, 20, "bold")
    FONT_H2 = (FONT_FAMILY, 13, "bold")
    FONT_SUBTITLE = (FONT_FAMILY, 12, "bold")
    FONT_BODY = (FONT_FAMILY, 12)
    FONT_BUTTON = (FONT_FAMILY, 12, "bold")
    FONT_SMALL = (FONT_FAMILY, 11)
    FONT_TINY = (FONT_FAMILY, 10)
    FONT_MONO = "Consolas"

    CORNER_RADIUS = 10
    PADDING = 10
    PADDING_SMALL = 6
    LEFT_PANEL_WIDTH = 380
    # Card rhythm: inner horizontal padding, space between section cards and
    # the title/control/helper steps inside a card.
    CARD_PADDING = 16
    SECTION_GAP = 16
    TITLE_GAP = 8
    HINT_GAP = 6
    PREVIEW_PADDING = 6


# --- File and folder layout ------------------------------------------------
LOG_FOLDER_NAME = "PinkRobinEncoder_Logs"
APP_SETTINGS_FILENAME = "pink_robin_settings.json"
TEMP_DIR_BASE = f"{APP_NAME.replace(' ', '_')}_Temp"
LOGO_FILENAME = "pink_robin_logo.png"
PASSLOG_FILENAME_BASE = "pink_robin_passlog"


# --- Logging ---------------------------------------------------------------
LOG_LEVEL = logging.INFO
LOG_FILE_RETENTION_DAYS = 7
LOG_FORMAT = (
    "%(asctime)s - %(levelname)s - [%(module)s:%(funcName)s:%(lineno)d] - %(message)s"
)
LOG_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"


# --- Source material -------------------------------------------------------
SOURCE_MATERIAL_OPTIONS = {
    "clean": "Clean",
    "modern": "Modern",
    "film": "Vintage",
    "animation": "Animation",
}
DEFAULT_SOURCE_MATERIAL = "modern"
SOURCE_COMPLEXITY_THRESHOLDS = {"clean": 0.08, "film": 0.20}


# --- FFmpeg executables ----------------------------------------------------
FFMPEG_EXE_BASE = "ffmpeg"
FFPROBE_EXE_BASE = "ffprobe"


def get_platform_exe_name(base_name: str) -> str:
    """Return the platform executable name."""
    return f"{base_name}.exe"


FFMPEG_EXE = get_platform_exe_name(FFMPEG_EXE_BASE)
FFPROBE_EXE = get_platform_exe_name(FFPROBE_EXE_BASE)


# --- Metadata --------------------------------------------------------------
METADATA_USER_FIELDS = ["title", "artist", "year", "studio"]


# --- Analysis and stills ---------------------------------------------------
CROP_DETECT_DURATION = 10
CROP_DETECT_OPTIONS = [
    "None",
    "Auto-Detect",
    "1.33 (4:3)",
    "1.66 (Gunnar)",
    "1.77 (16:9)",
    "1.85 (Theatrical)",
    "2.00",
    "2.35 (Anamorphic)",
    "2.39 (Anamorphic)",
    "Custom",
]
DEFAULT_CROP_MODE = "Auto-Detect"
NUM_PREVIEW_STILLS = 10
PREVIEW_STILL_EXTENSION = ".jpg"
PREVIEW_STILL_QUALITY = 4
PREVIEW_STILL_MAX_EDGE = 1280  # decoded previews stay small so redraws stay cheap
FINAL_STILL_EXTENSION = ".png"
NUM_PALETTE_COLORS = 8
PALETTE_HEIGHT_RATIO = 0.08


# --- VMAF ------------------------------------------------------------------
VMAF_MODEL_FILENAME = "vmaf_v0.6.1.json"
VMAF_NUM_THREADS = 0
VMAF_SCORE_GUIDE = {
    (95, 101): ("✅", "Prime Cut! (Looks just like the original)", Theme.SUCCESS),
    (90, 95): ("👍", "Good Stuff (Hard to tell the difference)", Theme.PRIMARY),
    (80, 90): ("👌", "Decent (A bit rough around the edges)", Theme.TEXT_SECONDARY),
    (60, 80): ("🤔", "Rough (Needs some work)", Theme.ERROR),
    (0, 60): ("❌", "Forget About It! (A real mess)", Theme.ERROR),
}


# --- Filters and muxing ----------------------------------------------------
# Lanczos is the sharpest resampler shipped with this FFmpeg build. The extra
# flags force accurate rounding, full chroma interpolation and full chroma
# input, which is what keeps 4:2:0 scaling free of colour fringing.
SCALE_FLAGS = "lanczos+accurate_rnd+full_chroma_int+full_chroma_inp"
AUDIO_SAMPLE_RATE = 48000
AUDIO_RESAMPLE_FILTER = (
    f"aresample=resampler=soxr:out_sample_rate={AUDIO_SAMPLE_RATE}:dither_method=triangular_hp"
)
# ITU-R BS.775 downmix with 3 dB of headroom built into the coefficients, so a
# hot theatrical mix cannot clip the AAC encoder.
SURROUND_TO_STEREO_PAN = (
    "pan=stereo|FL=0.707*FL+0.707*FC+0.707*SL|FR=0.707*FR+0.707*FC+0.707*SR"
)
SURROUND_LAYOUT = "5.1"
MP4_HEVC_TAG = "hvc1"
FFMPEG_PROGRESS_INTERVAL_SEC = 0.25
PERFORMANCE_LOG_FILENAME = "pink_robin_perf.json"


# --- Advanced presets ------------------------------------------------------
# Schema per preset:
#   video_codec, rate_control_mode, encoder_preset, profile, pix_fmt,
#   crf_levels | video_kbps_levels, tuning{common, <material>}, audio_bitrate,
#   denoise/sharpen filters, target_resolution, target_width.
STANDARD_PRESETS = {
    "THE_CAPO": {
        "name": "Studio H.264",
        "output_name": "Theatrical",
        "description": "CRF-based theatrical master. Plays everywhere, tuned for film grain.",
        "container": ".mp4",
        "video_codec": "libx264",
        "rate_control_mode": "crf",
        "crf_levels": {"Lean": 20, "Standard": 18, "Prime Cut": 16},
        "encoder_preset": "slow",
        "profile": "high",
        "pix_fmt": "yuv420p",
        "target_resolution": "1080p",
        "audio_bitrate": "256k",
        "sharpen": "cas=strength=0.15",
        "tuning": {
            "common": {
                "keyint": 360,
                "min-keyint": 1,
                "scenecut": 40,
                "bframes": 8,
                "ref": 8,
                # Measured: +0.36 / +0.70 VMAF for -1% / -6% bits against the
                # x264 default (aq-mode 1) on the two tuning references.
                "aq-mode": 2,
                "mbtree": 1,
                "qcomp": "0.9",
                "merange": 48,
            },
            "clean": {"psy-rd": "0.8,0.10", "deblock": "-1,-1"},
            "modern": {"psy-rd": "1.0,0.15", "deblock": "-1,-1"},
            "film": {"psy-rd": "1.1,0.20", "deblock": "0,0"},
            "animation": {
                "psy-rd": "0.4,0.00",
                "aq-strength": "0.7",
                "deblock": "1,1",
                "bframes": 10,
                "ref": 10,
            },
        },
    },
    "THE_SOLDIER": {
        "name": "Web H.264",
        "output_name": "Web.x264",
        "description": "Two-pass ABR for predictable web delivery. Pushes x264 hard.",
        "container": ".mp4",
        "video_codec": "libx264",
        "rate_control_mode": "2pass_abr",
        "video_kbps_levels": {"Lean": 2500, "Standard": 3500, "Prime Cut": 5000},
        "bufsize_multiplier": 2.0,
        "encoder_preset": "veryslow",
        "profile": "high",
        "pix_fmt": "yuv420p",
        "target_resolution": "1080p",
        "audio_bitrate": "192k",
        "sharpen": "cas=strength=0.15",
        "tuning": {
            "common": {
                "keyint": 360,
                "min-keyint": 1,
                "scenecut": 40,
                "subme": 11,
                "merange": 48,
                "trellis": 2,
                "b-adapt": 2,
                "bframes": 16,
                "ref": 16,
                "rc-lookahead": 60,
                "qcomp": "0.9",
                "mbtree": 1,
            },
            # aq-mode 3 measured +0.14 VMAF over mode 2 for +10-12% bits, so
            # mode 2 is the better trade for a size-predictable preset.
            "clean": {"aq-mode": 2, "psy-rd": "1.0,0.15", "deblock": "-1,-1"},
            "modern": {
                "aq-mode": 2,
                "psy-rd": "1.0,0.15",
                "deblock": "-1,-1",
            },
            "film": {
                "aq-mode": 2,
                "psy-rd": "1.2,0.20",
                "deblock": "-1,-1",
                "ipratio": "1.1",
            },
            "animation": {
                "aq-mode": 2,
                "deblock": "1,1",
                "psy-rd": "0.4,0.00",
                "aq-strength": "0.7",
            },
        },
    },
    "THE_GHOST": {
        "name": "Web H.265",
        "output_name": "Web.x265",
        "description": "Two-pass ABR HEVC at 10-bit. Half the size of x264 at the same quality.",
        "container": ".mp4",
        "video_codec": "libx265",
        "rate_control_mode": "2pass_abr",
        "video_kbps_levels": {"Lean": 2500, "Standard": 3500, "Prime Cut": 5000},
        "bufsize_multiplier": 2.0,
        "encoder_preset": "slow",
        "profile": "main10",
        "pix_fmt": "yuv420p10le",
        "target_resolution": "source",
        "audio_bitrate": "192k",
        "sharpen": "cas=strength=0.15",
        "tuning": {
            "common": {
                "rd": 4,
                "rdoq-level": 2,
                # Fixed-size ABR, so the mode's extra bits are redistributed
                # rather than added. sao=0 measured +0.11/+0.27 VMAF at no cost.
                "aq-mode": 3,
                "sao": 0,
                "b-adapt": 2,
                "rc-lookahead": 80,
                "subme": 5,
                "keyint": 360,
                "min-keyint": 1,
                "scenecut": 40,
                "slow-firstpass": 1,
                "log-level": "warning",
            },
            "clean": {"psy-rd": "1.5", "psy-rdoq": "1.0"},
            "modern": {"psy-rd": "2.0", "psy-rdoq": "1.5", "aq-strength": "1.1"},
            "film": {"psy-rd": "2.0", "psy-rdoq": "1.0", "aq-strength": "1.2", "deblock": "-1,-1"},
            "animation": {"bframes": 12, "deblock": "1,1", "psy-rd": "0.4", "aq-strength": "0.7"},
        },
    },
}

FAST_PRESETS = {
    "THE_HITMAN": {
        "name": "Express H.264",
        "output_name": "Fast.x264",
        "description": "CRF x264 with a fast preset. Good picture in a fraction of the time.",
        "container": ".mp4",
        "video_codec": "libx264",
        "rate_control_mode": "crf",
        "crf_levels": {"Lean": 23, "Standard": 21, "Prime Cut": 19},
        "encoder_preset": "fast",
        "profile": "high",
        "pix_fmt": "yuv420p",
        "target_resolution": "1080p",
        "audio_bitrate": "192k",
        "sharpen": "cas=strength=0.2",
        "tuning": {
            "common": {
                "keyint": 360,
                "min-keyint": 1,
                "scenecut": 40,
                "bframes": 3,
                "ref": 3,
                "aq-mode": 2,
                "mbtree": 1,
                "qcomp": "0.9",
                "merange": 48,
            },
            "animation": {
                "bframes": 6,
                "ref": 5,
                "deblock": "1,1",
                "psy-rd": "0.4,0.00",
                "aq-strength": "0.7",
            },
        },
    },
    "THE_ROCKET": {
        "name": "Express H.265",
        "output_name": "Fast.x265",
        "description": "CRF HEVC at 10-bit with a faster preset. Efficient exports, less waiting.",
        "container": ".mp4",
        "video_codec": "libx265",
        "rate_control_mode": "crf",
        "crf_levels": {"Lean": 25, "Standard": 23, "Prime Cut": 21},
        # Measured: x265 "faster" costs 1.9-3.5 VMAF against "medium" at the
        # same CRF, for 1.5x the speed. Medium is the honest express setting.
        "encoder_preset": "medium",
        "profile": "main10",
        "pix_fmt": "yuv420p10le",
        "target_resolution": "source",
        "audio_bitrate": "192k",
        "sharpen": "cas=strength=0.2",
        "tuning": {
            "common": {
                "rd": 4,
                "rdoq-level": 1,
                # CRF preset: aq-mode 3 measured +0.28 VMAF for +19% bits and
                # sao=0 +0.15 for +1%, so the default mode plus sao=0 wins.
                "aq-mode": 2,
                "sao": 0,
                "qg-size": 8,
                "b-adapt": 2,
                "rc-lookahead": 60,
                "subme": 4,
                "keyint": 360,
                "min-keyint": 1,
                "scenecut": 40,
                "hist-scenecut": 1,
                "scenecut-aware-qp": 1,
                "merange": 57,
                "log-level": "warning",
            },
            "clean": {"psy-rd": "1.2", "psy-rdoq": "1.0", "ipratio": "1.1"},
            "modern": {"psy-rd": "1.8", "psy-rdoq": "1.8", "ipratio": "1.1"},
            "film": {
                "psy-rd": "2.2",
                "psy-rdoq": "2.0",
                "deblock": "-2,-2",
                "ipratio": "1.1",
            },
            "animation": {"bframes": 10, "deblock": "1,1", "psy-rd": "0.4", "aq-strength": "0.7"},
        },
    },
}

WORKFLOW_PRESETS = {
    "THE_HEIST": {
        "name": "Social Vertical",
        "output_name": "Social",
        "description": "Vertical 1080-wide master for Reels, Shorts and TikTok.",
        "container": ".mp4",
        "video_codec": "libx264",
        "rate_control_mode": "2pass_abr",
        "video_kbps_levels": {"Lean": 3500, "Standard": 6500, "Prime Cut": 10000},
        "bufsize_multiplier": 2.0,
        "encoder_preset": "slow",
        "profile": "high",
        "pix_fmt": "yuv420p",
        "target_width": 1080,
        "audio_bitrate": "192k",
        "force_stereo": True,
        "sharpen": "cas=strength=0.4",
        "tuning": {
            "common": {
                "bframes": 3,
                "b-adapt": 2,
                "ref": 4,
                "aq-mode": 2,
                "psy-rd": "1.1,0.25",
                "mbtree": 1,
                "qcomp": "0.9",
                "merange": 48,
                "keyint": 360,
                "min-keyint": 1,
                "scenecut": 40,
            }
        },
    },
    "THE_JOB": {
        "name": "Target Size",
        "output_name": "Target_MB",
        "description": "Two-pass ABR that lands on an exact file size.",
        "container": ".mp4",
        "video_codec": "libx264",
        "rate_control_mode": "2pass_abr",
        "default_target_mb": 199,
        "min_bitrate_kbps": 100,
        "max_bitrate_kbps": 50000,
        "encoder_preset": "slow",
        "profile": "high",
        "pix_fmt": "yuv420p",
        "target_resolution": "1080p",
        "audio_bitrate": "128k",
        "audio_bitrate_kbps": 128,
        "sharpen": "cas=strength=0.15",
        "tuning": {"common": {"aq-mode": 2, "keyint": 360, "min-keyint": 1, "scenecut": 40}},
    },
}


# The bundled FFmpeg is built with libfdk_aac only; there is no fallback path.
AUDIO_CODEC = "libfdk_aac"


# --- Resolution helpers ----------------------------------------------------
RESOLUTIONS = {
    "HD": {"width": 1280, "height": 720},
    "FHD": {"width": 1920, "height": 1080},
    "UHD": {"width": 3840, "height": 2160},
    "FHD_PORTRAIT": {"width": 1080, "height": 1920},
}


# --- Preset schema validation ----------------------------------------------
def validate_presets() -> None:
    """Validate every preset dict. Raises ValueError listing all problems."""
    problems: list[str] = []
    seen: set[str] = set()
    groups = (
        ("STANDARD", STANDARD_PRESETS),
        ("FAST", FAST_PRESETS),
        ("WORKFLOW", WORKFLOW_PRESETS),
    )
    for group_name, group in groups:
        for pid, preset in group.items():
            if not isinstance(preset, dict):
                problems.append(f"{group_name}/{pid}: preset must be a dict")
                continue
            if pid in seen:
                problems.append(f"Duplicate preset id: {pid}")
            seen.add(pid)
            for key in ("name", "output_name", "description", "container",
                        "video_codec", "rate_control_mode"):
                if not preset.get(key):
                    problems.append(f"{group_name}/{pid}: missing {key!r}")
            if preset.get("video_codec") not in ("libx264", "libx265"):
                problems.append(f"{group_name}/{pid}: unsupported video_codec")
            mode = preset.get("rate_control_mode")
            if mode == "crf":
                if set(preset.get("crf_levels", {})) != set(Quality.LEVELS):
                    problems.append(f"{group_name}/{pid}: crf_levels must cover {Quality.LEVELS}")
            elif mode == "2pass_abr":
                if "video_kbps_levels" not in preset and pid != "THE_JOB":
                    problems.append(f"{group_name}/{pid}: 2pass_abr needs video_kbps_levels")
            else:
                problems.append(f"{group_name}/{pid}: unknown rate_control_mode {mode!r}")
            if not preset.get("encoder_preset"):
                problems.append(f"{group_name}/{pid}: missing encoder_preset")
            target = preset.get("target_resolution")
            if target is not None and target not in EXPORT_RESOLUTIONS:
                problems.append(f"{group_name}/{pid}: unknown target_resolution {target!r}")
            if not preset.get("target_resolution") and not preset.get("target_width"):
                problems.append(f"{group_name}/{pid}: needs target_resolution or target_width")
            tuning = preset.get("tuning", {})
            if not isinstance(tuning, dict) or "common" not in tuning:
                problems.append(f"{group_name}/{pid}: tuning must define 'common'")
            for material, params in tuning.items():
                if not isinstance(params, dict):
                    problems.append(f"{group_name}/{pid}: tuning[{material}] must be a dict")
    for intent_id, intent in QUALITY_INTENTS.items():
        for key in ("label", "hint", "x264_crf", "x265_crf", "audio_kbps"):
            if key not in intent:
                problems.append(f"QUALITY_INTENTS/{intent_id}: missing {key!r}")
    for budget_id, budget in SPEED_BUDGETS.items():
        for key in ("label", "hint", "x264_preset", "x265_preset"):
            if key not in budget:
                problems.append(f"SPEED_BUDGETS/{budget_id}: missing {key!r}")
    if DEFAULT_QUALITY_INTENT not in QUALITY_INTENTS:
        problems.append("DEFAULT_QUALITY_INTENT is not a known intent")
    if DEFAULT_SPEED_BUDGET not in SPEED_BUDGETS:
        problems.append("DEFAULT_SPEED_BUDGET is not a known budget")
    if DEFAULT_EXPORT_RESOLUTION not in EXPORT_RESOLUTIONS:
        problems.append("DEFAULT_EXPORT_RESOLUTION is not a known resolution")
    if AUDIO_CODEC != "libfdk_aac":
        problems.append("AUDIO_CODEC must be libfdk_aac (no fallback builds)")
    if problems:
        raise ValueError("Preset validation failed:\n- " + "\n- ".join(problems))

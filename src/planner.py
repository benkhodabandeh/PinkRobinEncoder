# planner.py
"""
Encode planning for Pink Robin Encoder.

The planner is the single place where a decision is made about *how* a video
will be encoded. Two callers feed it:

* guided mode - four plain-language answers (quality, time, resolution, size)
* advanced mode - one of the catalogue presets plus the quality ladder

Both are resolved into the same immutable :class:`Plan`, which ``encoding.py``
turns into an FFmpeg command line. Keeping the decision here means the command
builder never has to guess, and every number in the UI comes from the same
math the encoder will use.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import config
import utils

# --- Throughput model ------------------------------------------------------
# Output megapixels per second of a modern 8-core desktop at 1080p-class
# content. Used only for the time estimate; a matching entry in the
# performance log always wins over this table.
# Megapixels per second, measured on 1080p24 encodes (mean of both tuning
# references, single process, all cores). These are first-encode estimates:
# estimate() replaces them with measured history as soon as a job finishes.
_THROUGHPUT_MPPS: dict[str, dict[str, float]] = {
    "libx264": {
        "ultrafast": 200.0,
        "superfast": 140.0,
        "veryfast": 95.0,
        "faster": 79.0,
        "fast": 61.0,
        "medium": 55.0,
        "slow": 40.0,
        "slower": 20.0,
        "veryslow": 12.0,
        "placebo": 6.0,
    },
    "libx265": {
        "ultrafast": 60.0,
        "superfast": 45.0,
        "veryfast": 35.0,
        "faster": 32.0,
        "fast": 28.0,
        "medium": 22.0,
        "slow": 8.0,
        "slower": 2.2,
        "veryslow": 1.6,
        "placebo": 0.8,
    },
}

# Bits per pixel per frame at CRF 23 for 1080p24 live action. Other CRF values
# are derived from the standard 6-point-per-doubling rule.
# Measured on the two tuning references at CRF 23, 1080p24: the film-style
# excerpt needed 0.051 bpp with x264 and 0.040 with x265.
_BPP_AT_CRF23 = {"libx264": 0.050, "libx265": 0.040}

# The detailed reference needed 2.1x the bits-per-pixel of the film excerpt for
# the same CRF; clean digital sources need less than either.
_COMPLEXITY_FACTOR = {"clean": 0.80, "modern": 1.0, "film": 2.0, "animation": 0.85}

_ANCHOR_PIXELS = 1920 * 1080


def classify_complexity(bits_per_pixel: float) -> str:
    """Map a bits-per-pixel measurement onto a source material class."""
    if bits_per_pixel <= config.SOURCE_COMPLEXITY_THRESHOLDS["clean"]:
        return "clean"
    if bits_per_pixel >= config.SOURCE_COMPLEXITY_THRESHOLDS["film"]:
        return "film"
    return "modern"


def even(value: float) -> int:
    """Round to the nearest even integer, never below 2 (chroma-safe)."""
    return max(2, int(round(value / 2.0)) * 2)


# --- Source facts ----------------------------------------------------------
@dataclass(frozen=True)
class SourceFacts:
    """Measured properties of the input file."""

    width: int = 0
    height: int = 0
    fps: float = 0.0
    duration: float = 0.0
    bitrate: int = 0
    pix_fmt: str = ""
    bit_depth: int = 8
    hdr: bool = False
    channels: int = 0
    sample_rate: int = 0

    @classmethod
    def from_info(cls, info: dict[str, Any] | None) -> SourceFacts:
        info = info or {}
        video = info.get("video_stream") or {}
        audio = info.get("audio_stream") or {}
        pix_fmt = str(video.get("pix_fmt", "")).lower()
        transfer = str(video.get("color_transfer", "")).lower()
        hdr = any(
            marker in transfer
            for marker in ("pq", "hlg", "smpte2084", "smpte2086", "arib-std-b67")
        )
        return cls(
            width=int(info.get("width", 0) or 0),
            height=int(info.get("height", 0) or 0),
            fps=float(info.get("frame_rate", 0) or 0),
            duration=float(info.get("duration", 0) or 0),
            bitrate=int(info.get("bit_rate", 0) or 0),
            pix_fmt=pix_fmt,
            bit_depth=_bit_depth(video),
            hdr=hdr,
            channels=int(audio.get("channels", 0) or 0),
            sample_rate=int(audio.get("sample_rate", 0) or 0),
        )

    @property
    def pixels(self) -> int:
        return self.width * self.height

    @property
    def is_portrait(self) -> bool:
        return self.height > self.width > 0

    @property
    def bits_per_pixel(self) -> float:
        if not self.pixels or self.fps <= 0 or self.bitrate <= 0:
            return 0.0
        return self.bitrate / (self.pixels * self.fps)

    @property
    def complexity(self) -> str:
        bpp = self.bits_per_pixel
        return classify_complexity(bpp) if bpp > 0 else config.DEFAULT_SOURCE_MATERIAL

    @property
    def has_audio(self) -> bool:
        return self.channels > 0


def _bit_depth(video: dict[str, Any]) -> int:
    raw = video.get("bits_per_raw_sample")
    if raw and str(raw).isdigit() and int(raw) > 8:
        return int(raw)
    pix_fmt = str(video.get("pix_fmt", "")).lower()
    if any(token in pix_fmt for token in ("10", "p10")):
        return 10
    if any(token in pix_fmt for token in ("12", "p12")):
        return 12
    return 8


# --- Resolution ------------------------------------------------------------
def output_dimensions(
    facts: SourceFacts, resolution_key: str, target_width: int = 0
) -> tuple[int, int]:
    """Return the delivery size for a resolution choice, preserving aspect.

    Explicit choices are honoured in both directions: selecting 4K for a 1080p
    master upscales, selecting 720p for a 4K master downscales. ``source``
    leaves the frame untouched. Portrait sources use a portrait target box, so
    "1080p" means 1080x1920 for a vertical video rather than a letterboxed
    608x1080.
    """
    src_w, src_h = facts.width, facts.height
    if src_w <= 0 or src_h <= 0:
        return src_w, src_h
    if target_width > 0:
        return even(target_width), even(src_h * target_width / src_w)

    spec = config.EXPORT_RESOLUTIONS.get(resolution_key) or {}
    box_w, box_h = int(spec.get("width", 0)), int(spec.get("height", 0))
    if box_w <= 0 or box_h <= 0:
        return src_w, src_h
    if facts.is_portrait:
        box_w, box_h = box_h, box_w

    ratio = min(box_w / src_w, box_h / src_h)
    out_w, out_h = even(src_w * ratio), even(src_h * ratio)
    if (out_w, out_h) == (src_w, src_h):
        return src_w, src_h
    return out_w, out_h


# --- Plan ------------------------------------------------------------------
@dataclass(frozen=True)
class Plan:
    """A complete, self-contained encode recipe."""

    key: str
    label: str
    video_codec: str
    rate_control: str            # "crf" or "abr"
    encoder_preset: str
    profile: str
    pix_fmt: str
    target_width: int
    target_height: int
    crf: int | None = None
    bitrate_kbps: int | None = None
    two_pass: bool = False
    tune: str = ""
    params: tuple[tuple[str, str], ...] = ()
    denoise: str = ""
    sharpen: str = ""
    audio_bitrate_kbps: int = 192
    audio_channels: int = 0      # 0 keeps the source layout
    container: str = ".mp4"
    target_mb: float = 0.0

    @property
    def params_dict(self) -> dict[str, str]:
        return dict(self.params)

    @property
    def is_hevc(self) -> bool:
        return self.video_codec == "libx265"

    @property
    def scales(self) -> bool:
        return self.target_width > 0 and self.target_height > 0

    def to_dict(self) -> dict[str, Any]:
        data = {
            "key": self.key,
            "label": self.label,
            "video_codec": self.video_codec,
            "rate_control": self.rate_control,
            "encoder_preset": self.encoder_preset,
            "profile": self.profile,
            "pix_fmt": self.pix_fmt,
            "target_width": self.target_width,
            "target_height": self.target_height,
            "crf": self.crf,
            "bitrate_kbps": self.bitrate_kbps,
            "two_pass": self.two_pass,
            "tune": self.tune,
            "params": [list(item) for item in self.params],
            "denoise": self.denoise,
            "sharpen": self.sharpen,
            "audio_bitrate_kbps": self.audio_bitrate_kbps,
            "audio_channels": self.audio_channels,
            "container": self.container,
            "target_mb": self.target_mb,
        }
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Plan:
        payload = dict(data)
        payload["params"] = tuple(tuple(item) for item in payload.get("params", ()))
        return cls(**payload)


# --- Bitrate math ----------------------------------------------------------
def bitrate_for_target(target_mb: float, duration: float, audio_kbps: int) -> int:
    """Video bitrate that makes the finished file land on ``target_mb``."""
    if duration <= 0 or target_mb <= 0:
        return 0
    total_bits = target_mb * 1024 * 1024 * 8
    audio_bits = audio_kbps * 1000 * duration
    kbps = (total_bits - audio_bits) / (duration * 1000)
    return max(100, min(int(kbps), 50000))


def crf_bitrate_estimate(facts: SourceFacts, plan: Plan) -> int:
    """Estimate the average video bitrate a CRF plan will produce."""
    if plan.crf is None:
        return plan.bitrate_kbps or 0
    base_bpp = _BPP_AT_CRF23[plan.video_codec]
    bpp = base_bpp * (2 ** ((23 - plan.crf) / 6.0))
    bpp *= _COMPLEXITY_FACTOR.get(facts.complexity, 1.0)
    fps = facts.fps or 24.0
    pixels = plan.target_width * plan.target_height
    return max(50, int(pixels * fps * bpp / 1000))


# --- Guided plan -----------------------------------------------------------
def build_guided_plan(
    facts: SourceFacts,
    quality: str = config.DEFAULT_QUALITY_INTENT,
    speed: str = config.DEFAULT_SPEED_BUDGET,
    resolution: str = config.DEFAULT_EXPORT_RESOLUTION,
    target_mode: str = config.DEFAULT_TARGET_MODE,
    target_mb: float = 0.0,
    codec_preference: str = config.DEFAULT_CODEC_PREFERENCE,
) -> Plan:
    """Turn the guided answers into a complete plan."""
    intent = config.QUALITY_INTENTS.get(quality) or config.QUALITY_INTENTS[
        config.DEFAULT_QUALITY_INTENT
    ]
    budget = config.SPEED_BUDGETS.get(speed) or config.SPEED_BUDGETS[
        config.DEFAULT_SPEED_BUDGET
    ]
    out_w, out_h = output_dimensions(facts, resolution)
    downscaling = facts.height > 0 and out_h < facts.height

    codec = _guided_codec(facts, out_h, codec_preference)
    crf = intent_crf(intent, codec)
    crf += crf_height_offset(codec, out_h)
    crf += int(budget.get("x265_crf_delta" if codec == "libx265" else "x264_crf_delta", 0))

    audio_kbps = int(intent["audio_kbps"])
    audio_channels = 0
    if facts.channels > 8:
        audio_channels, audio_kbps = 6, 384
    elif facts.channels > 2:
        audio_kbps = max(audio_kbps, 384)

    two_pass = target_mode == "size" and target_mb > 0 and facts.duration > 0
    bitrate = (
        bitrate_for_target(target_mb, facts.duration, audio_kbps) if two_pass else None
    )

    denoise = intent["denoise"] if (downscaling or quality == "compact") else ""
    sharpen_strength = float(intent["sharpen"])
    sharpen = f"cas=strength={sharpen_strength:g}" if downscaling and sharpen_strength > 0 else ""

    params = _guided_params(codec, out_h, budget)
    label = " · ".join(
        part
        for part in (
            "HEVC" if codec == "libx265" else "H.264",
            intent["label"],
            config.EXPORT_RESOLUTIONS.get(resolution, {}).get("label", ""),
        )
        if part
    )
    return Plan(
        key="guided",
        label=label,
        video_codec=codec,
        rate_control="abr" if two_pass else "crf",
        encoder_preset=budget["x265_preset" if codec == "libx265" else "x264_preset"],
        profile=hevc_profile() if codec == "libx265" else "high",
        pix_fmt=hevc_pix_fmt() if codec == "libx265" else "yuv420p",
        target_width=out_w,
        target_height=out_h,
        crf=None if two_pass else crf,
        bitrate_kbps=bitrate,
        two_pass=two_pass,
        params=tuple(sorted(params.items())),
        denoise=denoise,
        sharpen=sharpen,
        audio_bitrate_kbps=audio_kbps,
        audio_channels=audio_channels,
        target_mb=float(target_mb) if two_pass else 0.0,
    )


def intent_crf(intent: dict[str, Any], codec: str) -> int:
    """The intent's CRF for this codec, adjusted for an 8-bit HEVC build."""
    if codec == "libx265":
        if not utils.supports_ten_bit_hevc():
            return int(intent.get("x265_crf_8bit", intent["x265_crf"]))
        return int(intent["x265_crf"])
    return int(intent["x264_crf"])


def hevc_pix_fmt() -> str:
    """10-bit when the bundled libx265 can encode it, 8-bit when it cannot."""
    return "yuv420p10le" if utils.supports_ten_bit_hevc() else "yuv420p"


def hevc_profile() -> str:
    return "main10" if utils.supports_ten_bit_hevc() else "main"


def crf_height_offset(codec: str, out_h: int) -> int:
    """CRF correction that holds a VMAF target steady across delivery sizes."""
    table = config.CRF_HEIGHT_OFFSETS.get(codec) or {}
    if not table:
        return 0
    bucket = min(table, key=lambda height: abs(height - out_h))
    return int(table[bucket])


def scale_bitrate(
    base_kbps: int, codec: str, out_w: int, out_h: int, facts: SourceFacts
) -> int:
    """Scale a 1080p-anchored preset bitrate to the delivery size and source."""
    if base_kbps <= 0:
        return base_kbps
    exponent = config.ABR_RESOLUTION_EXPONENT.get(codec, 0.80)
    pixels = max(out_w * out_h, 1)
    scaled = base_kbps * (pixels / _ANCHOR_PIXELS) ** exponent
    scaled *= config.ABR_COMPLEXITY_FACTOR.get(facts.complexity, 1.0)
    return max(50, int(round(scaled)))


def _guided_codec(facts: SourceFacts, out_h: int, preference: str = "auto") -> str:
    """HEVC where it pays off, H.264 where compatibility matters more."""
    if preference == "h265":
        return "libx265"
    if preference == "h264":
        return "libx264"
    if facts.bit_depth >= 10 or out_h >= 1440:
        return "libx265"
    return "libx264"


def _guided_params(codec: str, out_h: int, budget: dict[str, Any]) -> dict[str, Any]:
    """Encoder parameters derived from the delivery size."""
    if codec == "libx265":
        params: dict[str, Any] = {
            "rd": 4 if budget["x265_preset"] in ("slower", "veryslow") else 3,
            "rdoq-level": 2,
            "aq-mode": 3,
            "aq-strength": "1.0",
            "psy-rd": "2.0",
            "psy-rdoq": "1.0",
            "b-adapt": 2,
            "bframes": 6 if out_h >= 1440 else 8,
            "ref": 4 if out_h >= 1440 else 5,
            "rc-lookahead": 40,
            "subme": 4,
            "keyint": 360,
            "min-keyint": 1,
            "scenecut": 40,
            "log-level": "warning",
        }
        return params

    ref = 4 if out_h >= 1440 else (12 if out_h <= 800 else 8)
    return {
        "keyint": 360,
        "min-keyint": 1,
        "scenecut": 40,
        "bframes": 8 if out_h < 1440 else 6,
        "ref": ref,
        "aq-mode": 1,
        "aq-strength": "1.0",
        "psy-rd": "1.0,0.15",
        "deblock": "-1,-1",
        "mbtree": 1,
        "qcomp": "0.9",
        "merange": 48,
    }


# --- Advanced plan ---------------------------------------------------------
def plan_from_preset(
    preset_id: str,
    preset: dict[str, Any],
    facts: SourceFacts,
    quality_level: str = config.Quality.DEFAULT_LEVEL,
    resolution: str = config.DEFAULT_EXPORT_RESOLUTION,
    target_mb: float = 0.0,
    source_material: str = config.DEFAULT_SOURCE_MATERIAL,
) -> Plan:
    """Resolve a catalogue preset plus the current UI state into a plan."""
    codec = str(preset["video_codec"])
    two_pass = preset.get("rate_control_mode") == "2pass_abr"

    target_width = int(preset.get("target_width", 0) or 0)
    preset_resolution = preset.get("target_resolution", config.DEFAULT_EXPORT_RESOLUTION)
    chosen_resolution = resolution if resolution != "source" else preset_resolution
    out_w, out_h = output_dimensions(facts, chosen_resolution, target_width)
    if out_w <= 0 or out_h <= 0:
        out_w, out_h = facts.width, facts.height

    audio_kbps = _audio_kbps(preset)
    if target_mb > 0:
        bitrate: int | None = bitrate_for_target(target_mb, facts.duration, audio_kbps)
    elif two_pass and preset_id == "THE_JOB":
        bitrate = bitrate_for_target(
            float(preset.get("default_target_mb", 199)), facts.duration, audio_kbps
        )
    elif two_pass:
        base_kbps = int(preset.get("video_kbps_levels", {}).get(quality_level, 2500))
        bitrate = scale_bitrate(base_kbps, codec, out_w, out_h, facts)
        bitrate = max(int(preset.get("min_bitrate_kbps", 100)), bitrate)
        bitrate = min(int(preset.get("max_bitrate_kbps", 50000)), bitrate)
    else:
        bitrate = None

    params = dict(preset.get("tuning", {}).get("common", {}))
    params.update(preset.get("tuning", {}).get(source_material, {}))
    if two_pass and codec == "libx265":
        # A slow first pass doubles the wall clock for a rounding-error gain.
        params["slow-firstpass"] = 0

    crf = None
    if not two_pass:
        crf = int(preset.get("crf_levels", {}).get(quality_level, 20))

    pix_fmt = str(preset.get("pix_fmt", "yuv420p10le" if codec == "libx265" else "yuv420p"))
    profile = str(preset.get("profile", "main10" if codec == "libx265" else "high"))
    if codec == "libx265" and not utils.supports_ten_bit_hevc():
        # The bundled encoder is 8-bit here; asking for 10-bit would be
        # silently downgraded by FFmpeg, so say what will really happen.
        pix_fmt, profile = "yuv420p", "main"

    return Plan(
        key=preset_id,
        label=str(preset.get("name", preset_id)),
        video_codec=codec,
        rate_control="abr" if two_pass else "crf",
        encoder_preset=str(preset.get("encoder_preset", "slow")),
        profile=profile,
        pix_fmt=pix_fmt,
        target_width=out_w,
        target_height=out_h,
        crf=crf,
        bitrate_kbps=bitrate,
        two_pass=two_pass,
        tune=str(preset.get("tune", "") or ""),
        params=tuple(sorted((str(k), str(v)) for k, v in params.items())),
        denoise=str(preset.get("denoise", "") or ""),
        sharpen=str(preset.get("sharpen", "") or ""),
        audio_bitrate_kbps=audio_kbps,
        audio_channels=2 if preset.get("force_stereo") else 0,
        container=str(preset.get("container", ".mp4")),
        target_mb=float(target_mb) if target_mb > 0 else 0.0,
    )


def _audio_kbps(preset: dict[str, Any]) -> int:
    raw = str(preset.get("audio_bitrate", "192k"))
    digits = "".join(ch for ch in raw if ch.isdigit())
    return int(digits) if digits else 192


# --- Estimates -------------------------------------------------------------
@dataclass(frozen=True)
class Estimate:
    """Human-facing predictions for a plan."""

    size_mb: float
    seconds: float
    bitrate_kbps: int
    source: str = "model"   # "model" or "history"

    @property
    def total_mb(self) -> float:
        return self.size_mb


def throughput_mpps(codec: str, preset: str) -> float:
    table = _THROUGHPUT_MPPS.get(codec, {})
    return table.get(preset, table.get("medium", 5.0))


def estimate(
    plan: Plan,
    facts: SourceFacts,
    history: list[dict[str, Any]] | None = None,
) -> Estimate:
    """Predict size and duration for a plan, refining with past encodes."""
    video_kbps = plan.bitrate_kbps or crf_bitrate_estimate(facts, plan)
    audio_kbps = plan.audio_bitrate_kbps if facts.has_audio else 0
    total_bytes = (video_kbps + audio_kbps) * 1000 * max(facts.duration, 0.0) / 8
    size_mb = total_bytes / (1024 * 1024)

    mpps = throughput_mpps(plan.video_codec, plan.encoder_preset)
    observed = _observed_throughput(plan, history or [])
    used_history = observed is not None
    if observed:
        mpps = observed
    out_mp = (plan.target_width * plan.target_height) / 1_000_000
    seconds = (out_mp * max(facts.duration, 0.0)) / mpps if mpps > 0 else 0.0
    if plan.two_pass:
        seconds *= 1.95
    return Estimate(
        size_mb=round(size_mb, 1),
        seconds=seconds,
        bitrate_kbps=int(video_kbps),
        source="history" if used_history else "model",
    )


def _observed_throughput(plan: Plan, history: list[dict[str, Any]]) -> float | None:
    """Average measured throughput for this codec/preset pair, if recorded."""
    samples: list[float] = []
    for record in history:
        if record.get("preset_id") != plan.key:
            continue
        if record.get("encoder_preset") != plan.encoder_preset:
            continue
        elapsed = float(record.get("elapsed_time", 0) or 0)
        pixels = float(record.get("pixels", 0) or 0)
        duration = float(record.get("duration", 0) or 0)
        if elapsed > 1 and pixels > 0 and duration > 0:
            samples.append(pixels * duration / 1_000_000 / elapsed)
    if len(samples) < 2:
        return None
    samples.sort()
    return samples[len(samples) // 2]


# --- Explanation -----------------------------------------------------------
def describe(plan: Plan, facts: SourceFacts) -> str:
    """One-line technical summary of what the plan will do."""
    parts = [
        "HEVC 10-bit" if plan.is_hevc else "H.264",
        f"CRF {plan.crf}" if plan.rate_control == "crf" and plan.crf is not None
        else f"{plan.bitrate_kbps or 0} kbps two-pass",
        plan.encoder_preset,
        f"{plan.target_width}×{plan.target_height}" if plan.scales else "source size",
        f"AAC {plan.audio_bitrate_kbps} kbps" if facts.has_audio else "no audio",
    ]
    return " · ".join(parts)


def describe_scaling(plan: Plan, facts: SourceFacts) -> str:
    """Explain the scaling step, or that there is none."""
    if not plan.scales or (plan.target_width, plan.target_height) == (facts.width, facts.height):
        return "Frame size stays as shot."
    if plan.target_height < facts.height:
        return (
            f"Downscales {facts.height}p to {plan.target_height}p with Lanczos "
            "and full chroma interpolation."
        )
    return f"Upscales {facts.height}p to {plan.target_height}p with Lanczos."


def describe_audio(plan: Plan, facts: SourceFacts) -> str:
    """Explain the audio path in plain language."""
    if not facts.has_audio:
        return "The source has no audio track."
    layout = "stereo" if plan.audio_channels == 2 else f"{facts.channels} channels"
    if facts.channels > 2 and plan.audio_channels == 2:
        return f"Downmixes {facts.channels} channels to stereo (ITU-R BS.775)."
    if facts.channels == 1:
        return "Mono source, encoded as-is."
    return f"Keeps {layout} at {plan.audio_bitrate_kbps} kbps."

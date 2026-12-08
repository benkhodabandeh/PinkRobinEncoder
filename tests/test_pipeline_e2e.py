"""End-to-end pipeline test: generate a clip, probe it, encode it, verify it.

Skipped when no system FFmpeg is available. The bundled build is not required
here - the point is to exercise the real command construction, filter graph and
muxing path against a live encoder, including the time it takes to reach the
first encoded frame.
"""

import os
import shutil
import subprocess
import time

import pytest

import analysis
import config
import encoding
import planner
import utils

# Prefer the bundled build: it is what ships, and it carries libfdk_aac.
FFMPEG = utils.get_ffmpeg_path() or shutil.which("ffmpeg")
FFPROBE = utils.get_ffprobe_path() or shutil.which("ffprobe")

pytestmark = pytest.mark.skipif(
    not (FFMPEG and FFPROBE),
    reason="requires ffmpeg and ffprobe (bundled in bin/ or on PATH)",
)

def _encoder_available(name: str) -> bool:
    result = subprocess.run(  # noqa: S603 - fixed local binary, no shell
        [FFMPEG, "-hide_banner", "-encoders"],
        capture_output=True,
        text=True,
        check=False,
    )
    return name in result.stdout


requires_x265 = pytest.mark.skipif(
    not (FFMPEG and _encoder_available("libx265")),
    reason="requires an ffmpeg build with libx265",
)


@pytest.fixture
def wired(monkeypatch):
    monkeypatch.setattr(utils, "get_ffmpeg_path", lambda: FFMPEG)
    monkeypatch.setattr(utils, "get_ffprobe_path", lambda: FFPROBE)
    if not _encoder_available("libfdk_aac"):
        # The shipped bundle always carries libfdk_aac; a stock system build
        # may not. The code path under test is identical.
        monkeypatch.setattr(config, "AUDIO_CODEC", "aac")


def _ffmpeg(*args: str) -> None:
    subprocess.run(  # noqa: S603 - fixed local binary, no shell
        [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", *args], check=True
    )


def make_source(path, *, size="1280x720", seconds=3, rate=24):
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={size}:rate={rate}",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=48000",
        "-t",
        str(seconds),
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-pix_fmt",
        "yuv420p",
        "-ac",
        "2",
        "-c:a",
        "aac",
        "-shortest",
        str(path),
    )


def build_job(source, tmp_path, plan, info):
    return {
        "job_id": "e2e",
        "mode": "simple",
        "input_file": str(source),
        "input_file_info": info,
        "destination_path": str(tmp_path / "out"),
        "metadata": {"title": "E2E Clip", "artist": "", "year": "2026", "studio": ""},
        "crop_mode": "None",
        "custom_crop_string": "",
        "temp_dir": str(tmp_path),
        "quality_level": "Standard",
        "source_material": "modern",
        "resolution": "720p",
        "target_mb_val": "50",
        "is_downmix_enabled": False,
        "is_stills_enabled": False,
        "job_num_str": "1/1",
        "plan": plan.to_dict(),
        "output_name": "Auto",
    }


def test_guided_encode_from_probe_to_output(wired, tmp_path):
    source = tmp_path / "source.mp4"
    make_source(source)

    info = analysis.get_video_info(str(source))
    assert info is not None
    assert (info["width"], info["height"]) == (1280, 720)
    assert info["has_audio"] is True

    facts = planner.SourceFacts.from_info(info)
    plan = planner.build_guided_plan(
        facts, quality="high", speed="fast", resolution="1080p"
    )
    assert (plan.target_width, plan.target_height) == (1920, 1080)

    job = build_job(source, tmp_path, plan, info)
    first_progress = []
    started = time.monotonic()

    def on_progress(data):
        if not first_progress:
            first_progress.append(time.monotonic() - started)

    ok, elapsed = encoding.run_job(job, on_progress, [], lambda: False)

    assert ok, "encode failed"
    assert os.path.exists(job["output_file"])
    assert elapsed < 120

    # The encoder must reach its first frame immediately: no source-wide
    # analysis pass may run before FFmpeg starts.
    assert first_progress, "no progress was reported"
    assert first_progress[0] < 5.0, f"first frame took {first_progress[0]:.2f}s"

    encoded = analysis.get_video_info(job["output_file"])
    assert encoded is not None
    assert (encoded["width"], encoded["height"]) == (1920, 1080)
    assert abs(encoded["duration"] - info["duration"]) < 0.5
    assert encoded["video_stream"]["codec_name"] == "h264"
    assert encoded["has_audio"] is True
    assert encoded["audio_stream"]["channels"] == 2


@requires_x265
def test_two_pass_hevc_preset_encode(wired, tmp_path):
    source = tmp_path / "hevc.mp4"
    make_source(source, seconds=2)

    info = analysis.get_video_info(str(source))
    facts = planner.SourceFacts.from_info(info)
    plan = planner.plan_from_preset(
        "THE_GHOST", config.STANDARD_PRESETS["THE_GHOST"], facts
    )
    assert plan.two_pass is True and plan.video_codec == "libx265"

    job = build_job(source, tmp_path, plan, info)
    ok, elapsed = encoding.run_job(job, lambda data: None, [], lambda: False)
    assert ok, "two-pass encode failed"
    assert elapsed < 180

    encoded = analysis.get_video_info(job["output_file"])
    assert encoded is not None
    assert encoded["video_stream"]["codec_name"] == "hevc"
    expected_depth = "yuv420p10le" if utils.supports_ten_bit_hevc() else "yuv420p"
    assert encoded["video_stream"]["pix_fmt"] == expected_depth
    # The pass log is written next to the temp files and must be cleaned up.
    assert not [name for name in os.listdir(tmp_path) if name.startswith("passlog")]


def test_surround_source_is_downmixed_to_stereo(wired, tmp_path):
    source = tmp_path / "surround.mkv"
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=640x360:rate=24",
        "-f",
        "lavfi",
        "-i",
        "sine=frequency=440:sample_rate=44100",
        "-af",
        "pan=5.1|FL=c0|FR=c0|FC=c0|LFE=c0|BL=c0|BR=c0",
        "-t",
        "2",
        "-c:v",
        "libx264",
        "-preset",
        "ultrafast",
        "-c:a",
        "aac",
        "-ac",
        "6",
        "-shortest",
        str(source),
    )

    info = analysis.get_video_info(str(source))
    assert info is not None
    assert info["audio_stream"]["channels"] == 6

    facts = planner.SourceFacts.from_info(info)
    plan = planner.Plan(
        **{
            **planner.build_guided_plan(facts, quality="high", speed="fast").__dict__,
            "audio_channels": 2,
            "audio_bitrate_kbps": 192,
        }
    )
    chain = encoding.build_audio_chain(plan, facts)
    assert config.SURROUND_TO_STEREO_PAN in chain

    job = build_job(source, tmp_path, plan, info)
    ok, _ = encoding.run_job(job, lambda data: None, [], lambda: False)
    assert ok

    encoded = analysis.get_video_info(job["output_file"])
    assert encoded is not None
    assert encoded["audio_stream"]["channels"] == 2
    assert int(encoded["audio_stream"]["sample_rate"]) == config.AUDIO_SAMPLE_RATE

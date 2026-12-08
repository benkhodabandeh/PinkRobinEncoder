"""Unit tests for FFmpeg command construction (no subprocess is started)."""

import os

import pytest

import config
import encoding
import planner


def make_facts(**overrides):
    base = {
        "width": 1920,
        "height": 1080,
        "fps": 24.0,
        "duration": 60.0,
        "bitrate": 8_000_000,
        "pix_fmt": "yuv420p",
        "bit_depth": 8,
        "channels": 2,
        "sample_rate": 48000,
    }
    base.update(overrides)
    return planner.SourceFacts(**base)


def make_plan(**overrides):
    base = {
        "key": "test",
        "label": "Test",
        "video_codec": "libx264",
        "rate_control": "crf",
        "encoder_preset": "slow",
        "profile": "high",
        "pix_fmt": "yuv420p",
        "target_width": 1280,
        "target_height": 720,
        "crf": 20,
        "params": (("keyint", "360"),),
        "audio_bitrate_kbps": 192,
    }
    base.update(overrides)
    return planner.Plan(**base)


def make_job(**overrides):
    job = {
        "job_id": "unit",
        "input_file": os.path.join("C:", "media", "in.mp4"),
        "output_file": os.path.join("C:", "media", "out.mp4"),
        "metadata": {"title": "Film", "artist": "Someone", "year": "2024"},
        "crop_mode": "None",
        "custom_crop_string": "",
        "input_file_info": {},
    }
    job.update(overrides)
    return job


# --- Video filter graph ----------------------------------------------------
def test_filter_order_is_crop_denoise_scale_sharpen_format():
    job = make_job(crop_mode="Custom", custom_crop_string="1920:800:0:140")
    plan = make_plan(
        denoise="hqdn3d=1.5:1.0:4:3",
        sharpen="cas=strength=0.2",
    )
    chain, width, height = encoding.build_filter_chain(job, plan, make_facts())
    parts = chain.split(",")
    assert parts[0] == "crop=1920:800:0:140"
    assert parts[1] == "hqdn3d=1.5:1.0:4:3"
    assert parts[2].startswith("scale=1280:720")
    assert parts[3] == "setsar=1"
    assert parts[4] == "cas=strength=0.2"
    assert parts[5] == "format=yuv420p"
    assert (width, height) == (1280, 720)


def test_no_scale_when_target_matches_the_source():
    plan = make_plan(target_width=1920, target_height=1080)
    chain, width, height = encoding.build_filter_chain(make_job(), plan, make_facts())
    assert "scale=" not in chain
    assert "setsar" not in chain
    assert (width, height) == (1920, 1080)


def test_scale_filter_uses_lanczos_and_full_chroma():
    plan = make_plan()
    chain, _, _ = encoding.build_filter_chain(make_job(), plan, make_facts())
    assert "flags=lanczos" in chain
    assert "full_chroma_int" in chain


def test_invalid_custom_crop_is_ignored():
    job = make_job(crop_mode="Custom", custom_crop_string="1920x800")
    chain, width, height = encoding.build_filter_chain(job, make_plan(), make_facts())
    assert "crop=" not in chain
    assert (width, height) == (1280, 720)


def test_crop_is_clamped_to_the_frame():
    facts = make_facts()
    job = make_job(crop_mode="Custom", custom_crop_string="1920:1080:100:100")
    chain, _, _ = encoding.build_filter_chain(job, make_plan(), facts)
    assert "crop=1920:1080:0:0" in chain


def test_auto_detect_crop_is_used():
    facts = make_facts()
    job = make_job(
        crop_mode="Auto-Detect",
        input_file_info={"auto_crop_string": "crop=1920:800:0:140"},
    )
    chain, _, _ = encoding.build_filter_chain(job, make_plan(), facts)
    assert chain.startswith("crop=1920:800:0:140")


# --- Audio filter graph ----------------------------------------------------
def test_surround_downmix_is_explicit_and_ordered():
    plan = make_plan(audio_channels=2)
    chain = encoding.build_audio_chain(plan, make_facts(channels=6, sample_rate=44100))
    parts = chain.split(",")
    assert parts[0] == "aformat=channel_layouts=5.1"
    assert parts[1] == config.SURROUND_TO_STEREO_PAN
    assert "soxr" in parts[2]


def test_stereo_source_needs_no_filter():
    assert encoding.build_audio_chain(make_plan(), make_facts()) == ""


def test_mono_upmix_uses_aformat():
    chain = encoding.build_audio_chain(make_plan(audio_channels=2), make_facts(channels=1))
    assert chain == "aformat=channel_layouts=stereo"


def test_44100_is_resampled_to_48k():
    chain = encoding.build_audio_chain(make_plan(), make_facts(sample_rate=44100))
    assert "aresample=resampler=soxr" in chain


def test_silent_source_produces_no_audio_filter():
    assert encoding.build_audio_chain(make_plan(audio_channels=2), make_facts(channels=0)) == ""


# --- Command construction --------------------------------------------------
def test_final_pass_command_structure():
    plan = make_plan()
    cmd = encoding.build_command(
        make_job(), plan, make_facts(), pass_num=1, total_passes=1,
        video_filter="format=yuv420p", audio_filter="",
    )
    joined = " ".join(cmd)
    # The bundled binary wins when present; only the name is contractual.
    assert cmd[0].endswith(config.FFMPEG_EXE)
    assert "-crf" in cmd and "20" in cmd
    assert "-preset" in cmd and "slow" in cmd
    assert "-c:a" in cmd and "libfdk_aac" in cmd
    assert "-b:a" in cmd and "192k" in cmd
    assert "+faststart" in joined
    assert "-x264-params" in cmd
    assert joined.endswith("out.mp4")


def test_first_pass_is_video_only_and_writes_to_null():
    plan = make_plan(two_pass=True, rate_control="abr", bitrate_kbps=3000, crf=None)
    cmd = encoding.build_command(
        make_job(), plan, make_facts(), pass_num=1, total_passes=2,
        video_filter="", audio_filter="", passlog="passlog_unit",
    )
    assert "-an" in cmd
    assert "-f" in cmd and os.devnull in cmd
    assert "-pass" in cmd and "1" in cmd
    assert "out.mp4" not in cmd


def test_hevc_final_pass_tags_hvc1_and_keeps_params():
    plan = make_plan(
        video_codec="libx265",
        pix_fmt="yuv420p10le",
        profile="main10",
        two_pass=True,
        rate_control="abr",
        bitrate_kbps=4000,
        crf=None,
    )
    cmd = encoding.build_command(
        make_job(), plan, make_facts(), pass_num=2, total_passes=2,
        video_filter="", audio_filter="", passlog="passlog_unit",
    )
    assert "-tag:v" in cmd and "hvc1" in cmd
    params = cmd[cmd.index("-x265-params") + 1]
    assert "pass=2" in params
    assert "stats=passlog_unit" in params
    assert "vbv-maxrate=" in params


def test_unknown_metadata_keys_are_dropped():
    job = make_job(metadata={"title": "Film", "bad key": "x; rm -rf /"})
    cmd = encoding.build_command(
        make_job() | {"metadata": job["metadata"]},
        make_plan(),
        make_facts(),
        pass_num=1,
        total_passes=1,
        video_filter="",
        audio_filter="",
    )
    assert "title=Film" in cmd
    assert not any("bad key" in item for item in cmd)


def test_multichannel_audio_gets_a_channel_floor():
    plan = make_plan(audio_bitrate_kbps=192)
    cmd = encoding.build_command(
        make_job(), plan, make_facts(channels=6), pass_num=1, total_passes=1,
        video_filter="", audio_filter="",
    )
    assert "384k" in cmd


# --- Job resolution --------------------------------------------------------
def test_resolve_uses_a_stored_plan():
    plan = make_plan()
    job = make_job(plan=plan.to_dict(), output_name="Auto")
    resolved, facts, name = encoding.resolve(job)
    assert resolved == plan
    assert name == "Auto"
    assert facts.width == 0  # empty input_file_info


def test_resolve_builds_a_preset_plan():
    the_job = make_job(
        preset_id="THE_CAPO",
        quality_level="Prime Cut",
        resolution="720p",
        source_material="film",
        input_file_info={
            "width": 1920,
            "height": 1080,
            "duration": 60.0,
            "frame_rate": 24.0,
            "video_stream": {"pix_fmt": "yuv420p"},
            "audio_stream": {"channels": 2, "sample_rate": "48000"},
        },
    )
    plan, facts, name = encoding.resolve(the_job)
    assert plan.crf == 16
    assert (plan.target_width, plan.target_height) == (1280, 720)
    assert name == "Theatrical"
    assert facts.channels == 2


def test_resolve_rejects_unknown_presets():
    with pytest.raises(ValueError):
        encoding.resolve(make_job(preset_id="NOPE"))


def test_output_name_falls_back_to_auto():
    _, _, name = encoding.resolve(make_job(plan=make_plan().to_dict()))
    assert name == "Auto"

"""Unit tests for the encode planner (pure math, no FFmpeg)."""

import config
import planner
import utils


def facts(**overrides):
    base = {
        "width": 1920,
        "height": 1080,
        "fps": 24.0,
        "duration": 600.0,
        "bitrate": 8_000_000,
        "pix_fmt": "yuv420p",
        "bit_depth": 8,
        "channels": 2,
        "sample_rate": 48000,
    }
    base.update(overrides)
    return planner.SourceFacts(**base)


# --- Resolution ------------------------------------------------------------
def test_source_resolution_is_untouched():
    assert planner.output_dimensions(facts(), "source") == (1920, 1080)


def test_downscale_to_720p():
    assert planner.output_dimensions(facts(), "720p") == (1280, 720)


def test_same_resolution_is_a_noop():
    assert planner.output_dimensions(facts(), "1080p") == (1920, 1080)


def test_upscale_to_4k():
    assert planner.output_dimensions(facts(), "2160p") == (3840, 2160)


def test_anamorphic_source_keeps_its_aspect():
    width, height = planner.output_dimensions(facts(height=800), "2160p")
    assert width == 3840
    assert height == 1600
    assert width % 2 == 0 and height % 2 == 0


def test_portrait_source_uses_a_portrait_box():
    assert planner.output_dimensions(facts(width=1080, height=1920), "1080p") == (1080, 1920)


def test_target_width_override():
    assert planner.output_dimensions(facts(), "source", target_width=1080) == (1080, 608)


# --- Guided plans ----------------------------------------------------------
def test_1080p_uses_h264_for_compatibility():
    plan = planner.build_guided_plan(facts(), quality="high", resolution="1080p")
    assert plan.video_codec == "libx264"
    assert plan.pix_fmt == "yuv420p"
    assert plan.profile == "high"


def test_4k_uses_hevc_at_the_depth_the_encoder_supports():
    plan = planner.build_guided_plan(facts(), quality="high", resolution="2160p")
    assert plan.video_codec == "libx265"
    if utils.supports_ten_bit_hevc():
        assert (plan.pix_fmt, plan.profile) == ("yuv420p10le", "main10")
    else:
        # Asking an 8-bit libx265 for 10-bit is silently downgraded by FFmpeg.
        assert (plan.pix_fmt, plan.profile) == ("yuv420p", "main")


def test_ten_bit_source_stays_ten_bit():
    plan = planner.build_guided_plan(facts(pix_fmt="yuv420p10le", bit_depth=10), resolution="1080p")
    assert plan.video_codec == "libx265"


def test_crf_ladder_increases_with_compression():
    values = [
        planner.build_guided_plan(facts(), quality=key).crf
        for key in ("archive", "high", "balanced", "compact")
    ]
    assert values == sorted(values)
    assert len(set(values)) == 4


def test_time_budget_controls_encoder_preset():
    assert planner.build_guided_plan(facts(), speed="unlimited").encoder_preset == "veryslow"
    assert planner.build_guided_plan(facts(), speed="balanced").encoder_preset == "slow"
    assert planner.build_guided_plan(facts(), speed="fast").encoder_preset == "fast"


def test_downscale_denoises_before_scale_and_sharpens_after():
    plan = planner.build_guided_plan(
        facts(width=3840, height=2160), quality="compact", resolution="1080p"
    )
    assert plan.denoise.startswith("hqdn3d")
    assert plan.sharpen.startswith("cas=")


def test_upscale_does_not_sharpen():
    plan = planner.build_guided_plan(facts(), quality="high", resolution="2160p")
    assert plan.sharpen == ""


def test_surround_audio_gets_a_higher_bitrate():
    plan = planner.build_guided_plan(facts(channels=6), quality="balanced")
    assert plan.audio_bitrate_kbps >= 384
    assert plan.audio_channels == 0


def test_more_than_eight_channels_folds_to_51():
    plan = planner.build_guided_plan(facts(channels=12), quality="high")
    assert plan.audio_channels == 6


def test_target_size_switches_to_two_pass():
    plan = planner.build_guided_plan(
        facts(), quality="high", target_mode="size", target_mb=100
    )
    assert plan.two_pass is True
    assert plan.rate_control == "abr"
    assert plan.crf is None
    assert plan.bitrate_kbps is not None


def test_target_bitrate_lands_near_the_requested_size():
    plan = planner.build_guided_plan(facts(), target_mode="size", target_mb=100)
    estimate = planner.estimate(plan, facts())
    assert 95 <= estimate.size_mb <= 100.5


def test_bitrate_for_target_is_clamped():
    assert planner.bitrate_for_target(0.001, 600, 128) >= 100
    assert planner.bitrate_for_target(10_000, 60, 128) <= 50_000


# --- Preset plans ----------------------------------------------------------
def test_preset_uses_its_own_target_resolution():
    plan = planner.plan_from_preset(
        "THE_CAPO", config.STANDARD_PRESETS["THE_CAPO"], facts(), resolution="source"
    )
    assert (plan.target_width, plan.target_height) == (1920, 1080)


def test_preset_resolution_override_wins():
    plan = planner.plan_from_preset(
        "THE_CAPO", config.STANDARD_PRESETS["THE_CAPO"], facts(), resolution="720p"
    )
    assert (plan.target_width, plan.target_height) == (1280, 720)


def test_preset_merges_source_material_tuning():
    preset = config.STANDARD_PRESETS["THE_CAPO"]
    film = planner.plan_from_preset("THE_CAPO", preset, facts(), source_material="film")
    clean = planner.plan_from_preset("THE_CAPO", preset, facts(), source_material="clean")
    assert film.params_dict["psy-rd"] == "1.1,0.20"
    assert clean.params_dict["psy-rd"] == "0.8,0.10"
    assert film.params_dict["keyint"] == "360"
    # aq-mode 2 measured better than the x264 default in every preset.
    assert film.params_dict["aq-mode"] == "2"


def test_hevc_two_pass_relaxes_the_first_pass():
    plan = planner.plan_from_preset(
        "THE_GHOST", config.STANDARD_PRESETS["THE_GHOST"], facts()
    )
    assert plan.two_pass is True
    assert plan.params_dict["slow-firstpass"] == "0"


def test_target_size_preset_derives_bitrate_from_duration():
    plan = planner.plan_from_preset(
        "THE_JOB", config.WORKFLOW_PRESETS["THE_JOB"], facts(), target_mb=199
    )
    assert plan.bitrate_kbps and plan.bitrate_kbps > 2000


def test_social_preset_is_width_constrained_and_stereo():
    plan = planner.plan_from_preset(
        "THE_HEIST", config.WORKFLOW_PRESETS["THE_HEIST"], facts(channels=6)
    )
    assert plan.target_width == 1080
    assert plan.audio_channels == 2


# --- Measured corrections (see docs/TUNING.md) -----------------------------
def test_720p_lowers_crf_so_quality_holds():
    plan = planner.build_guided_plan(facts(), quality="high", resolution="720p")
    reference = planner.build_guided_plan(facts(), quality="high", resolution="1080p")
    assert plan.video_codec == reference.video_codec == "libx264"
    assert plan.crf == reference.crf - 2
    assert planner.crf_height_offset("libx264", 720) == -2


def test_4k_raises_crf_because_vmaf_gains_with_size():
    plan = planner.build_guided_plan(facts(), quality="high", resolution="2160p")
    reference = planner.build_guided_plan(
        facts(pix_fmt="yuv420p10le", bit_depth=10), quality="high", resolution="1080p"
    )
    assert plan.video_codec == "libx265"
    assert plan.crf == reference.crf + 2
    assert planner.crf_height_offset("libx265", 2160) == 2


def test_fast_budget_compensates_the_hevc_preset_loss():
    ten_bit = facts(pix_fmt="yuv420p10le", bit_depth=10)
    fast = planner.build_guided_plan(ten_bit, quality="high", speed="fast")
    balanced = planner.build_guided_plan(ten_bit, quality="high", speed="balanced")
    assert fast.encoder_preset == "medium"
    assert fast.crf == balanced.crf - 2


def test_fast_budget_leaves_h264_crf_alone():
    fast = planner.build_guided_plan(facts(), quality="high", speed="fast")
    balanced = planner.build_guided_plan(facts(), quality="high", speed="balanced")
    assert fast.encoder_preset == "fast"
    assert fast.crf == balanced.crf


def test_abr_bitrate_scales_with_the_delivery_size():
    preset = config.STANDARD_PRESETS["THE_GHOST"]
    small = planner.plan_from_preset("THE_GHOST", preset, facts())
    # Same bits per pixel, so only the delivery size differs.
    large = planner.plan_from_preset(
        "THE_GHOST", preset, facts(width=3840, height=2160, bitrate=32_000_000)
    )
    assert small.bitrate_kbps and large.bitrate_kbps
    assert large.bitrate_kbps >= small.bitrate_kbps * 2


def test_abr_bitrate_follows_source_complexity():
    preset = config.STANDARD_PRESETS["THE_SOLDIER"]
    modern = planner.plan_from_preset("THE_SOLDIER", preset, facts())
    film = planner.plan_from_preset("THE_SOLDIER", preset, facts(bitrate=24_000_000))
    assert film.bitrate_kbps > modern.bitrate_kbps * 1.5


def test_catalogue_presets_never_upscale_on_their_own():
    for preset_id, preset in (
        ("THE_GHOST", config.STANDARD_PRESETS["THE_GHOST"]),
        ("THE_ROCKET", config.FAST_PRESETS["THE_ROCKET"]),
    ):
        plan = planner.plan_from_preset(preset_id, preset, facts(), resolution="source")
        assert (plan.target_width, plan.target_height) == (1920, 1080)


def test_quality_intents_publish_decreasing_vmaf_targets():
    order = ("archive", "high", "balanced", "compact")
    targets = [config.QUALITY_INTENTS[key]["target_vmaf"] for key in order]
    assert targets == sorted(targets, reverse=True)
    assert len(set(targets)) == len(targets)


# --- Estimates -------------------------------------------------------------
def test_estimate_scales_with_duration():
    plan = planner.build_guided_plan(facts(), quality="high", speed="fast")
    short = planner.estimate(plan, facts(duration=60))
    long = planner.estimate(plan, facts(duration=600))
    assert long.size_mb > short.size_mb
    assert long.seconds > short.seconds
    assert short.seconds > 0


def test_estimate_ignores_a_single_history_sample():
    plan = planner.build_guided_plan(facts(), quality="high", speed="fast")
    history = [
        {
            "preset_id": plan.key,
            "encoder_preset": plan.encoder_preset,
            "elapsed_time": 10.0,
            "pixels": 1920 * 1080,
            "duration": 60.0,
        }
    ]
    assert planner.estimate(plan, facts(), history).source == "model"


def test_estimate_uses_history_when_available():
    plan = planner.build_guided_plan(facts(), quality="high", speed="fast")
    record = {
        "preset_id": plan.key,
        "encoder_preset": plan.encoder_preset,
        "elapsed_time": 100.0,
        "pixels": plan.target_width * plan.target_height,
        "duration": 60.0,
    }
    estimate = planner.estimate(plan, facts(), [record, record])
    assert estimate.source == "history"
    assert estimate.seconds > 0


# --- Explanation -----------------------------------------------------------
def test_describe_mentions_the_major_choices():
    plan = planner.build_guided_plan(facts(), quality="high", resolution="1080p")
    text = planner.describe(plan, facts())
    assert "H.264" in text
    assert "CRF" in text
    assert "1920×1080" in text


def test_describe_scaling_and_audio():
    plan = planner.build_guided_plan(facts(width=3840, height=2160), resolution="1080p")
    assert "Downscales" in planner.describe_scaling(plan, facts(width=3840, height=2160))
    assert "stays" in planner.describe_scaling(plan, facts()).lower()

    stereo = planner.build_guided_plan(facts(channels=6), quality="high")
    stereo = planner.Plan(**{**stereo.__dict__, "audio_channels": 2})
    assert "BS.775" in planner.describe_audio(stereo, facts(channels=6))
    assert "no audio" in planner.describe_audio(plan, facts(channels=0))


def test_codec_preference_overrides_the_automatic_choice():
    # 4K would normally pick HEVC; asking for H.264 must win.
    plan = planner.build_guided_plan(facts(), resolution="2160p", codec_preference="h264")
    assert plan.video_codec == "libx264"
    assert plan.pix_fmt == "yuv420p"
    assert "H.264" in plan.label

    plan = planner.build_guided_plan(facts(), resolution="1080p", codec_preference="h265")
    assert plan.video_codec == "libx265"
    assert "HEVC" in plan.label


def test_codec_preference_keeps_the_measured_ladder_per_codec():
    h264 = planner.build_guided_plan(
        facts(), quality="high", resolution="1080p", codec_preference="h264"
    )
    h265 = planner.build_guided_plan(
        facts(), quality="high", resolution="1080p", codec_preference="h265"
    )
    assert h264.crf == config.QUALITY_INTENTS["high"]["x264_crf"]
    expected = config.QUALITY_INTENTS["high"]["x265_crf"]
    expected += planner.crf_height_offset("libx265", 1080)
    assert h265.crf == expected


def test_hevc_depth_is_never_advertised_beyond_the_bundled_encoder(monkeypatch):
    monkeypatch.setattr(planner, "hevc_pix_fmt", lambda: "yuv420p")
    monkeypatch.setattr(planner, "hevc_profile", lambda: "main")
    plan = planner.build_guided_plan(facts(), resolution="2160p", codec_preference="h265")
    assert plan.pix_fmt == "yuv420p"
    assert plan.profile == "main"


def test_complexity_classification():
    assert planner.classify_complexity(0.01) == "clean"
    assert planner.classify_complexity(0.12) == "modern"
    assert planner.classify_complexity(0.5) == "film"
    assert planner.SourceFacts.from_info({}).complexity == config.DEFAULT_SOURCE_MATERIAL

"""Contract tests for the preset catalogue and the guided-mode tables."""

import config

VALID_X264_PRESETS = {
    "ultrafast", "superfast", "veryfast", "faster", "fast",
    "medium", "slow", "slower", "veryslow", "placebo",
}
VALID_X265_PRESETS = {
    "ultrafast", "superfast", "veryfast", "faster", "fast",
    "medium", "slow", "slower", "veryslow", "placebo",
}


def _all_presets():
    combined = {}
    for source in (
        config.STANDARD_PRESETS,
        config.FAST_PRESETS,
        config.WORKFLOW_PRESETS,
    ):
        for preset_id, preset in source.items():
            assert preset_id not in combined, f"Duplicate preset id: {preset_id}"
            combined[preset_id] = preset
    return combined


def test_app_is_rebranded():
    assert config.APP_NAME == "Pink Robin Encoder"
    assert "Khodabandeh" not in config.APP_NAME
    assert "BKVideoEncoder" not in config.APP_NAME.replace(" ", "")


def test_version_is_v2_beta():
    assert config.APP_VERSION.startswith("2.0")
    assert "2.0" in config.APP_VERSION_LABEL


def test_audio_codec_is_fixed_libfdk_aac():
    assert config.AUDIO_CODEC == "libfdk_aac"


def test_expected_preset_ids():
    assert set(config.STANDARD_PRESETS) == {"THE_CAPO", "THE_SOLDIER", "THE_GHOST"}
    assert set(config.FAST_PRESETS) == {"THE_HITMAN", "THE_ROCKET"}
    assert set(config.WORKFLOW_PRESETS) == {"THE_HEIST", "THE_JOB"}


def test_every_preset_has_description():
    for preset_id, preset in _all_presets().items():
        description = preset.get("description", "")
        assert isinstance(description, str) and len(description) >= 20, (
            f"Preset {preset_id} needs a description (>=20 chars)"
        )


def test_video_codecs_are_only_x264_x265():
    for preset_id, preset in _all_presets().items():
        assert preset["video_codec"] in ("libx264", "libx265"), preset_id


def test_rate_control_modes_are_known():
    for preset_id, preset in _all_presets().items():
        assert preset["rate_control_mode"] in ("crf", "2pass_abr"), preset_id
        if preset["rate_control_mode"] == "crf":
            assert set(preset["crf_levels"]) == set(config.Quality.LEVELS), preset_id
        else:
            assert "video_kbps_levels" in preset or preset_id == "THE_JOB", preset_id


def test_containers_are_mp4():
    for preset_id, preset in _all_presets().items():
        assert preset["container"] == ".mp4", preset_id


def test_pix_fmt_matches_codec():
    for preset_id, preset in _all_presets().items():
        if preset["video_codec"] == "libx264":
            assert preset["pix_fmt"] == "yuv420p", preset_id
        else:
            assert preset["pix_fmt"] == "yuv420p10le", preset_id


def test_encoder_preset_names_are_real():
    for preset_id, preset in _all_presets().items():
        name = preset["encoder_preset"]
        valid = VALID_X265_PRESETS if preset["video_codec"] == "libx265" else VALID_X264_PRESETS
        assert name in valid, f"{preset_id} uses an unknown encoder preset {name!r}"


def test_targets_are_known():
    for preset_id, preset in _all_presets().items():
        if "target_resolution" in preset:
            assert preset["target_resolution"] in config.EXPORT_RESOLUTIONS, preset_id
        if "target_width" in preset:
            assert isinstance(preset["target_width"], int) and preset["target_width"] > 0


def test_tuning_blocks_define_common():
    for preset_id, preset in _all_presets().items():
        tuning = preset["tuning"]
        assert "common" in tuning, preset_id
        for material, params in tuning.items():
            assert isinstance(params, dict), f"{preset_id}/{material}"
            if material != "common":
                assert material in config.SOURCE_MATERIAL_OPTIONS, preset_id


def test_quality_levels_sane():
    assert config.Quality.LEVELS == ["Lean", "Standard", "Prime Cut"]
    assert config.Quality.DEFAULT_LEVEL == "Standard"
    assert config.DEFAULT_SOURCE_MATERIAL in config.SOURCE_MATERIAL_OPTIONS


def test_guided_tables_are_complete():
    for intent_id, intent in config.QUALITY_INTENTS.items():
        assert intent["label"] and intent["hint"], intent_id
        assert intent["x264_crf"] < intent["x265_crf"] + 10
    for budget_id, budget in config.SPEED_BUDGETS.items():
        assert budget["x264_preset"] in VALID_X264_PRESETS, budget_id
        assert budget["x265_preset"] in VALID_X265_PRESETS, budget_id
    assert set(config.TARGET_MODES) == {"quality", "size"}


def test_crf_ladder_is_monotonic():
    order = ("archive", "high", "balanced", "compact")
    crfs = [config.QUALITY_INTENTS[key]["x264_crf"] for key in order]
    assert crfs == sorted(crfs)
    assert len(set(crfs)) == len(crfs)


def test_export_resolutions_support_requested_heights():
    heights = {key: spec["height"] for key, spec in config.EXPORT_RESOLUTIONS.items()}
    assert heights["720p"] == 720
    assert heights["1080p"] == 1080
    assert heights["2160p"] == 2160
    assert heights["source"] == 0


def test_scaling_uses_lanczos_with_full_chroma():
    for token in ("lanczos", "accurate_rnd", "full_chroma_int", "full_chroma_inp"):
        assert token in config.SCALE_FLAGS


def test_audio_downmix_is_bs775_with_headroom():
    assert "pan=stereo" in config.SURROUND_TO_STEREO_PAN
    assert "0.707*FC" in config.SURROUND_TO_STEREO_PAN
    assert config.AUDIO_SAMPLE_RATE == 48000
    assert "soxr" in config.AUDIO_RESAMPLE_FILTER

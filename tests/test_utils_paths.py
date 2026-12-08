"""Unit tests for pure utility helpers (no FFmpeg, no GUI)."""

import utils


def test_sanitize_removes_illegal_chars():
    assert utils.sanitize_filename_component('a<b>c:d"e/f\\g|h?i*j') == "a b c d e f g h i j"
    assert utils.sanitize_filename_component("a<b>c", allow_spaces=False) == "a_b_c"
    assert utils.sanitize_filename_component("") == "Untitled"
    assert utils.sanitize_filename_component(None) == "Untitled"
    assert utils.sanitize_filename_component("   ") == "Untitled"


def test_sanitize_collapses_whitespace():
    assert utils.sanitize_filename_component("My   Movie___2024") == "My Movie 2024"


def test_format_eta():
    assert utils._format_eta(0) == "00:00:00"
    assert utils._format_eta(3661) == "01:01:01"
    assert utils._format_eta(-1) == "--:--:--"
    assert utils._format_eta(None) == "--:--:--"
    assert utils._format_eta("bad") == "--:--:--"


def test_parse_time_to_seconds():
    assert utils._parse_time_to_seconds("01:02:03.5") == 3723.5
    assert utils._parse_time_to_seconds("90") == 90.0
    assert utils._parse_time_to_seconds(None) == 0.0
    assert utils._parse_time_to_seconds("bad") == 0.0


def test_format_bytes():
    assert utils._format_bytes(0) == "0 B"
    assert utils._format_bytes(1536) == "1.5 KB"
    assert utils._format_bytes(-1) == "N/A"


def test_get_resolution_name():
    assert utils.get_resolution_name(3840, 2160) == "UHD"
    assert utils.get_resolution_name(1920, 1080) == "FHD"
    assert utils.get_resolution_name(1280, 720) == "HD"
    assert utils.get_resolution_name(640, 480) == "480p"
    assert utils.get_resolution_name(0, 0) == ""


def test_parse_filename_for_metadata():
    meta = utils.parse_filename_for_metadata("My.Movie.2024.1080p.BluRay.x264.mkv")
    assert meta["year"] == "2024"
    assert "My Movie" in meta["title"]
    assert utils.parse_filename_for_metadata("") == {"title": "", "year": ""}


def test_generate_output_path(tmp_path):
    folder, video = utils.generate_output_path(
        str(tmp_path),
        {"title": "Film", "artist": "Someone", "year": "2024", "resolution_name": "FHD",
         "output_name": "Web"},
        ".mp4",
    )
    assert folder is not None and video is not None
    assert tmp_path.joinpath("Film Someone 2024").is_dir()
    assert video.endswith("Film Someone 2024 - FHD - Web.mp4")


def test_crop_filter_for_wider_source():
    crop, width, height = utils.get_aspect_ratio_crop_filter(1920, 1080, "2.39 (Anamorphic)")
    assert crop.startswith("crop=")
    assert width == 1920 and height < 1080


def test_crop_filter_is_noop_for_matching_aspect():
    assert utils.get_aspect_ratio_crop_filter(1920, 1080, "1.77 (16:9)")[0] == ""

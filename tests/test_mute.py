import shutil
import subprocess

import pytest

from app.services.media import probe_media_file, strip_audio_track
from app.services.qualities import build_height_format_selector, build_quality_tiers

needs_ffmpeg = pytest.mark.skipif(not (shutil.which("ffmpeg") and shutil.which("ffprobe")), reason="ffmpeg ausente")


def test_default_selector_still_merges_audio():
    selector = build_height_format_selector(720)
    assert "bestaudio" in selector and "height<=720" in selector


def test_mute_selector_never_asks_for_a_separate_audio_track():
    selector = build_height_format_selector(720, with_audio=False)
    assert "bestaudio" not in selector
    assert selector.startswith("bestvideo[height<=720]") and selector.endswith("/worst")


def test_tiers_expose_both_selectors():
    info = {"formats": [{"vcodec": "avc1", "height": 1080}]}
    for tier in build_quality_tiers(info)["tiers"]:
        assert "bestaudio" in tier["selector"]
        assert "bestaudio" not in tier["selector_mute"]
        assert f"height<={tier['height']}" in tier["selector_mute"]


@needs_ffmpeg
def test_strip_audio_track_removes_audio_and_keeps_video(tmp_path):
    src = tmp_path / "clip.mp4"
    subprocess.run(
        [
            "ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=160x120:rate=10:duration=1",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=1", "-c:v", "libx264", "-c:a", "aac",
            "-shortest", str(src),
        ],
        check=True,
    )  # fmt: skip
    assert probe_media_file(str(src))["has_audio"] is True

    result = strip_audio_track(str(src))

    probe = probe_media_file(str(src))
    assert result["stripped"] is True
    assert probe["status"] == "valid" and probe["has_audio"] is False
    assert probe["vcodec"] == "h264" and probe["resolution"] == "160x120"
    assert [p.name for p in tmp_path.iterdir()] == ["clip.mp4"]  # sem sobras temporárias


@needs_ffmpeg
def test_strip_audio_track_fails_cleanly_on_invalid_file(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"nao e um video")
    with pytest.raises(RuntimeError):
        strip_audio_track(str(bad))
    assert [p.name for p in tmp_path.iterdir()] == ["bad.mp4"]

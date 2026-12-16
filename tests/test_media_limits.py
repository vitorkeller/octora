"""Validação do arquivo baixado e limites de duração/tamanho aplicados antes de entregar."""

import shutil
import subprocess

import pytest

from app.services import storage
from app.services.limits import MediaLimitError
from app.services.media import _drop_overlong, download_with_dedupe, validate_media_file

needs_ffmpeg = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg não está instalado")


@pytest.fixture
def mp4(tmp_path):
    path = tmp_path / "v.mp4"
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=duration=2:size=160x120:rate=10",
         "-f", "lavfi", "-i", "sine=duration=2", "-pix_fmt", "yuv420p", "-shortest", str(path)],
        check=True,
    )  # fmt: skip
    return str(path)


@needs_ffmpeg
def test_valid_file_returns_size_and_probe(mp4):
    size, probe = validate_media_file(mp4, wants_mute=False, log=lambda _l: None)
    assert size > 0 and probe["status"] != "invalid"


@needs_ffmpeg
def test_mute_removes_the_audio_track(mp4):
    _size, probe = validate_media_file(mp4, wants_mute=True, log=lambda _l: None)
    assert probe["has_audio"] is False


@needs_ffmpeg
def test_duration_above_the_limit_is_refused_even_when_the_site_did_not_announce_it(mp4, monkeypatch):
    monkeypatch.setattr("app.services.media.check_duration", lambda info: _raise_if_long(info, limit=1))
    with pytest.raises(MediaLimitError):
        validate_media_file(mp4, wants_mute=False, log=lambda _l: None)


def _raise_if_long(info, limit):
    from app.services.limits import check_duration

    check_duration(info, max_seconds=limit)


def test_empty_and_oversized_files_are_refused(tmp_path, monkeypatch):
    empty = tmp_path / "empty.mp4"
    empty.write_bytes(b"")
    with pytest.raises(FileNotFoundError, match="vazio"):
        validate_media_file(str(empty), False, lambda _l: None)

    big = tmp_path / "big.mp4"
    big.write_bytes(b"x" * 10)
    monkeypatch.setattr("app.services.media.MAX_DOWNLOAD_BYTES", 5)
    with pytest.raises(ValueError, match="tamanho máximo"):
        validate_media_file(str(big), False, lambda _l: None)


def test_garbage_file_is_invalid_when_ffprobe_is_available(tmp_path):
    if not shutil.which("ffprobe"):
        pytest.skip("ffprobe não está instalado")
    fake = tmp_path / "fake.mp4"
    fake.write_bytes(b"isto nao e um video" * 100)
    with pytest.raises(ValueError, match="inválido"):
        validate_media_file(str(fake), False, lambda _l: None)


# ------------------------------------------------------------------ download_with_dedupe (yt-dlp falso)


class FakeYDL:
    def __init__(self, raw):
        self.raw = raw
        self.params: dict = {}
        self.processed = None

    def extract_info(self, _url, download=False, process=True):
        assert download is False and process is False
        return self.raw

    def process_ie_result(self, raw, download=True):
        self.processed = raw
        return {"title": "ok"}


def test_single_video_over_the_limit_is_refused_before_downloading():
    ydl = FakeYDL({"id": "1", "duration": 10**6})
    with pytest.raises(MediaLimitError):
        download_with_dedupe(ydl, "https://x/v", lambda _l: None)
    assert ydl.processed is None  # nada foi baixado


def test_playlist_skips_the_videos_over_the_limit_and_keeps_the_rest():
    entries = [
        {"url": "https://x/1", "duration": 60},
        {"url": "https://x/2", "duration": 10**6},
        {"url": "https://x/3"},  # duração desconhecida: não bloqueia
    ]
    ydl, logs = FakeYDL({"_type": "playlist", "entries": entries}), []
    download_with_dedupe(ydl, "https://x/list", logs.append)
    assert [e["url"] for e in ydl.processed["entries"]] == ["https://x/1", "https://x/3"]
    assert any("acima do limite" in line for line in logs)


def test_playlist_where_every_video_is_too_long_is_refused():
    with pytest.raises(MediaLimitError):
        _drop_overlong([{"duration": 10**6}, {"duration": 10**7}], lambda _l: None)


def test_playlist_duplicates_are_removed_before_downloading():
    same = {"url": "https://cdn/a.mp4"}
    ydl = FakeYDL({"_type": "playlist", "entries": [same, dict(same)]})
    download_with_dedupe(ydl, "https://x/list", lambda _l: None)
    assert len(ydl.processed["entries"]) == 1


# ------------------------------------------------------------------ cota de disco


def test_registering_a_ready_file_does_not_count_its_size_twice(tmp_path, monkeypatch):
    """Regressão: o arquivo já está em WORK_DIR; somar o tamanho de novo recusava arquivos que cabiam."""
    work = tmp_path / "work"
    (work / "ready").mkdir(parents=True)
    monkeypatch.setattr(storage, "WORK_DIR", str(work))
    monkeypatch.setattr(storage, "READY_DIR", str(work / "ready"))
    monkeypatch.setattr(storage, "ensure_work_dirs", lambda: None)
    src = work / "v.mp4"
    src.write_bytes(b"x" * 600)
    monkeypatch.setattr(storage, "MAX_WORK_DIR_BYTES", 1000)  # 600 cabem; 600 + 600 não
    token, path = storage.register_ready_file(str(src), "v.mp4")
    assert token in storage.READY_FILES and path


def test_quota_error_is_a_dedicated_exception(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "WORK_DIR", str(tmp_path))
    monkeypatch.setattr(storage, "MAX_WORK_DIR_BYTES", 10)
    (tmp_path / "f").write_bytes(b"x" * 20)
    with pytest.raises(storage.QuotaExceededError):
        storage.ensure_work_quota()

import os

from app.services import storage


def test_register_and_expire_ready_file(tmp_path, monkeypatch):
    monkeypatch.setattr(storage, "READY_DIR", str(tmp_path / "ready"))
    monkeypatch.setattr(storage, "ensure_work_dirs", lambda: os.makedirs(storage.READY_DIR, exist_ok=True))
    src = tmp_path / "video.mp4"
    src.write_bytes(b"x" * 10)

    token, path = storage.register_ready_file(str(src), "Meu Vídeo.mp4")
    assert os.path.exists(path) and not src.exists()
    assert storage.READY_FILES[token]["media_type"] == "video/mp4"

    storage.READY_FILES[token]["created_at"] -= 10_000
    storage.cleanup_expired_ready_files()
    assert token not in storage.READY_FILES and not os.path.exists(path)


def test_safe_file_stem():
    assert storage.safe_file_stem("a/b:c*?  d") == "abc  d"
    assert storage.safe_file_stem("///", fallback="video") == "video"

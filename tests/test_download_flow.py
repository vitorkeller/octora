"""Fluxo completo de download: uma thread (DownloadJob) conversa com o navegador por eventos SSE.

Os testes "e2e" usam um servidor HTTP local com um vídeo de verdade (precisam do ffmpeg; sem ele são pulados) e o
yt-dlp real. Os demais trocam só a parte de rede por dublês, para checar as garantias do job.
"""

import json
import queue

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import download_job as job_module
from app.services.download_job import DownloadJob, JobOptions, sanitize_subtitle_lang
from app.services.limits import DownloadSlots, MediaLimitError
from app.services.profiles import build_domain_profile

client = TestClient(app)


def stream(url: str, **form) -> list[dict]:
    events = []
    with client.stream("POST", "/download-stream", data={"url": url, **form}) as response:
        assert response.status_code == 200
        for line in response.iter_lines():
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
    return events


def types(events):
    return [e["type"] for e in events]


def make_job(url="http://93.184.216.34/v.mp4", **options):
    profile = build_domain_profile(url, "", True, "", "", use_aria2=False, use_impersonate=False)
    slots = DownloadSlots(1)
    job = DownloadJob(url, "", profile, JobOptions(**options), slots.acquire(), file_id="job-test")
    return job, slots


def drain(job) -> list[dict]:
    """Roda o job na thread atual (a fila é ilimitada, então não trava) e devolve todos os eventos."""
    job.run()
    events = []
    while True:
        event = job.events.get_nowait()
        events.append(event)
        if event["type"] == "eof":
            return events


# ------------------------------------------------------------------ fluxo real (yt-dlp + servidor local)


def test_direct_video_is_downloaded_and_served_once(media_site, allow_loopback):
    events = stream(f"{media_site}/v.mp4")
    complete = [e for e in events if e["type"] == "complete"]
    assert len(complete) == 1 and types(events)[-1] == "complete" and "error" not in types(events)
    assert "progress" in types(events)
    (item,) = complete[0]["files"]
    assert item["filename"] == "v.mp4" and item["size_bytes"] > 0

    first = client.get(item["download_url"])
    assert first.status_code == 200 and len(first.content) == item["size_bytes"]
    assert first.headers["content-type"].startswith("video/")
    # O token é de uso único: o arquivo é apagado depois do envio ("Baixar novamente" precisa de um novo download).
    assert client.get(item["download_url"]).status_code == 404


def test_mute_option_returns_a_video_without_audio(media_site, allow_loopback):
    from app.services.media import probe_media_file

    events = stream(f"{media_site}/v.mp4", mute="true")
    complete = next(e for e in events if e["type"] == "complete")
    ready = [f for f in complete["summary"]["files"] if f["kind"] == "video"]
    assert ready and complete["summary"]["mute"] is True
    from app.services.storage import READY_FILES

    path = next(iter(READY_FILES.values()))["path"]
    assert probe_media_file(path).get("has_audio") is False


def test_video_tag_inside_a_page_is_downloaded(media_site, allow_loopback):
    complete = next(e for e in stream(f"{media_site}/page.html") if e["type"] == "complete")
    assert complete["video_count"] == 1


def test_video_url_hidden_in_a_script_is_found_by_the_fallback_discovery(media_site, allow_loopback):
    events = stream(f"{media_site}/script.html")
    assert any("FALLBACK_DISCOVERY" in e.get("line", "") for e in events)
    complete = next(e for e in events if e["type"] == "complete")
    assert complete["summary"]["source_kind"] != "page" and complete["video_count"] == 1


def test_missing_media_ends_with_a_single_readable_error(media_site, allow_loopback):
    events = stream(f"{media_site}/nao-existe.mp4")
    assert types(events).count("error") == 1 and "complete" not in types(events)
    error = next(e for e in events if e["type"] == "error")
    assert error["summary"]["failure_kind"] == "not_found" and "404" in error["error"]


def test_page_without_media_reports_no_media(media_site, allow_loopback):
    error = next(e for e in stream(f"{media_site}/empty.html") if e["type"] == "error")
    assert error["summary"]["failure_kind"] == "no_media"


def test_nothing_is_left_behind_after_a_finished_download(media_site, allow_loopback):
    import os

    from app.config import WORK_DIR

    stream(f"{media_site}/nao-existe.mp4")
    leftovers = [name for name in os.listdir(WORK_DIR) if name not in ("ready", "cookies")]
    assert leftovers == []
    assert os.listdir(os.path.join(WORK_DIR, "cookies")) == []


# ------------------------------------------------------------------ garantias do DownloadJob (sem rede)


def test_cancelled_job_emits_no_result_and_frees_the_slot():
    job, slots = make_job()
    job.cancel()
    events = drain(job)
    assert types(events)[-1] == "eof" and not {"complete", "error"} & set(types(events))
    assert slots.free == 1


def test_unexpected_exception_becomes_an_error_event_and_frees_the_slot(monkeypatch):
    """Regressão: uma exceção inesperada matava a thread em silêncio e o navegador ficava esperando para sempre."""
    job, slots = make_job()
    monkeypatch.setattr(DownloadJob, "_download_from_sources", lambda self: 1 / 0)
    events = drain(job)
    assert types(events)[-2:] == ["error", "eof"]
    assert "ZeroDivisionError" in events[-2]["error"]
    assert slots.free == 1


def test_duration_limit_stops_immediately_without_retrying_other_formats(monkeypatch):
    attempts = []

    def too_long(_ydl, _url, _log):
        attempts.append(1)
        raise MediaLimitError("O vídeo dura 99999 s e o limite deste servidor é 14400 s (4 h).")

    monkeypatch.setattr(job_module, "download_with_dedupe", too_long)
    job, slots = make_job()
    events = drain(job)
    error = next(e for e in events if e["type"] == "error")
    assert error["summary"]["failure_kind"] == "limit" and "99999" in error["error"]
    assert len(attempts) == 1  # não tenta os demais formatos nem as fontes alternativas
    assert slots.free == 1


def test_internal_alternative_sources_are_skipped(monkeypatch):
    job, _ = make_job("http://127.0.0.1:9/x.mp4")  # a própria fonte é interna
    events = drain(job)
    assert any("SSRF_SKIPPED" in e.get("line", "") for e in events)
    assert types(events)[-2:] == ["error", "eof"]


# ------------------------------------------------------------------ pequenos utilitários


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("pt-BR", "pt-BR"), (" en ", "en"), ("pt;rm -rf /", "ptrm-rf"), ("x" * 50, "x" * 20), ("", "")],
)
def test_subtitle_language_is_sanitized(raw, expected):
    assert sanitize_subtitle_lang(raw) == expected


def test_event_queue_is_unbounded_so_the_worker_never_blocks():
    job, _ = make_job()
    assert isinstance(job.events, queue.Queue) and job.events.maxsize == 0

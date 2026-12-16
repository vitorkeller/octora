"""Regras de admissão compartilhadas pelas rotas: rate limit, URL pública, cota de disco e IP do cliente."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.main import app
from app.routes import guards
from app.services import storage
from app.services.limits import RateLimiter

client = TestClient(app, raise_server_exceptions=False)
PUBLIC_URL = "http://93.184.216.34/video.mp4"


def fake_request(headers: dict | None = None, host: str = "9.9.9.9") -> Request:
    scope = {
        "type": "http",
        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
        "client": (host, 1234),
    }
    return Request(scope)


def test_client_ip_ignores_x_forwarded_for_by_default(monkeypatch):
    monkeypatch.setattr(guards, "TRUST_PROXY_HEADERS", False)
    assert guards.client_ip(fake_request({"X-Forwarded-For": "1.2.3.4"})) == "9.9.9.9"


def test_client_ip_uses_the_entry_added_by_the_trusted_proxy(monkeypatch):
    monkeypatch.setattr(guards, "TRUST_PROXY_HEADERS", True)
    request = fake_request({"X-Forwarded-For": "6.6.6.6 (forjado), 203.0.113.7"})
    assert guards.client_ip(request) == "203.0.113.7"  # a mais à direita é a do proxy; as outras vêm do cliente


def test_flag_accepts_the_usual_truthy_spellings():
    assert [guards.flag(v) for v in ("true", "TRUE", " 1 ", "on", "yes")] == [True] * 5
    assert [guards.flag(v) for v in ("false", "", "0", "off", "no")] == [False] * 5


@pytest.mark.parametrize("path", ["/debug", "/download-stream", "/download"])
def test_all_network_routes_reject_internal_urls(path):
    """Regressão: o /debug aceitava http://127.0.0.1 e fazia a requisição (SSRF)."""
    for target in ("http://127.0.0.1:8099/x", "http://localhost/x", "http://169.254.169.254/latest/meta-data"):
        response = client.post(path, data={"url": target})
        assert response.status_code == 400, (path, target, response.text)


def test_debug_never_calls_yt_dlp_for_an_internal_url(monkeypatch):
    called = []
    monkeypatch.setattr("app.routes.debug.yt_dlp.YoutubeDL", lambda *a, **k: called.append(1))
    assert client.post("/debug", data={"url": "http://127.0.0.1:1/"}).status_code == 400
    assert called == []


@pytest.mark.parametrize("path", ["/debug", "/download-stream", "/download"])
def test_rate_limit_applies_to_every_network_route(path, monkeypatch):
    monkeypatch.setattr(guards, "RATE_LIMITER", RateLimiter(max_requests=2, window_seconds=60))
    codes = [client.post(path, data={"url": "http://127.0.0.1/x"}).status_code for _ in range(4)]
    assert codes == [400, 400, 429, 429]


def test_full_disk_quota_answers_503_not_500(monkeypatch, request):
    """Regressão: estourar a cota levantava RuntimeError e a API respondia 500 com stack trace."""
    monkeypatch.setattr(storage, "MAX_WORK_DIR_BYTES", 0)
    filler = Path(storage.WORK_DIR) / "cota.bin"
    filler.write_bytes(b"x")
    request.addfinalizer(lambda: filler.unlink(missing_ok=True))
    response = client.post("/download-stream", data={"url": PUBLIC_URL})
    assert response.status_code == 503
    assert "espaço" in response.json()["detail"]


def test_setup_failure_does_not_leak_the_download_slot(monkeypatch):
    """Regressão: um erro depois de pegar a vaga a deixava presa; 3 erros e o servidor respondia 429 para sempre."""
    from app.routes import download

    def boom(*_a, **_k):
        raise RuntimeError("falha ao montar o perfil")

    monkeypatch.setattr(download, "build_domain_profile", boom)
    free_before = download.SLOTS.free
    for _ in range(download.SLOTS.size + 2):  # mais tentativas do que vagas
        assert client.post("/download-stream", data={"url": PUBLIC_URL}).status_code == 500
    assert download.SLOTS.free == free_before


def test_all_slots_busy_answers_429_immediately(monkeypatch):
    from app.routes import download

    held = [download.SLOTS.acquire() for _ in range(download.SLOTS.free)]
    try:
        response = client.post("/download-stream", data={"url": PUBLIC_URL})
        assert response.status_code == 429 and "simultâneos" in response.json()["detail"]
    finally:
        for lease in held:
            lease.release()


def test_slow_dns_does_not_freeze_the_event_loop(monkeypatch):
    """Regressão: `validate_public_url` (DNS) rodava direto na rota async e congelava todos os streams SSE."""
    import asyncio
    import socket
    import time

    import httpx

    def slow_dns(host, port, **_kwargs):
        time.sleep(0.6)
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]

    monkeypatch.setattr(socket, "getaddrinfo", slow_dns)

    async def scenario() -> float:
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as ac:
            slow = asyncio.create_task(ac.post("/download-stream", data={"url": "http://lento.example/v.mp4"}))
            started = time.perf_counter()
            # Devolve o controle ao loop: se algo bloqueante estiver rodando nele, este sleep demora muito mais.
            await asyncio.sleep(0.05)
            loop_delay = time.perf_counter() - started
            slow.cancel()
            return loop_delay

    # Com o bug, o DNS de 0,6 s rodava no próprio event loop e este sleep de 0,05 s levava ~0,6 s.
    assert asyncio.run(scenario()) < 0.3

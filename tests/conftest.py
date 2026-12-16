"""Configuração dos testes: usa uma área temporária isolada (nunca toca em pastas do projeto)."""

import os
import tempfile

# Precisa ser definido ANTES de importar a aplicação (app.config lê WORK_DIR no import).
os.environ.setdefault("WORK_DIR", tempfile.mkdtemp(prefix="octora_tests_"))

import functools
import http.server
import shutil
import subprocess
import threading

import pytest


@pytest.fixture(autouse=True)
def _fresh_state():
    """Cada teste começa sem histórico de rate limit e sem arquivos prontos de outros testes."""
    from app.routes import guards
    from app.services import storage

    guards.RATE_LIMITER.reset()
    storage.READY_FILES.clear()
    yield
    guards.RATE_LIMITER.reset()


@pytest.fixture
def allow_loopback(monkeypatch):
    """Desliga só a checagem de IP interno, para testar o fluxo completo contra um servidor em 127.0.0.1."""
    monkeypatch.setattr("app.services.urls.is_forbidden_ip", lambda _addr: False)


@pytest.fixture(scope="session")
def media_site(tmp_path_factory):
    """Servidor HTTP local com um vídeo real de 2 s e duas páginas HTML. Pula os testes sem ffmpeg."""
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg não está instalado")
    root = tmp_path_factory.mktemp("site")
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "testsrc=duration=2:size=160x120:rate=10",
         "-f", "lavfi", "-i", "sine=duration=2", "-pix_fmt", "yuv420p", "-shortest", str(root / "v.mp4")],
        check=True,
    )  # fmt: skip
    (root / "page.html").write_text(
        '<html><head><title>Pagina</title></head><body><video src="/v.mp4"></video></body></html>', encoding="utf-8"
    )
    # O yt-dlp (extrator genérico) não entende este player: só a varredura do HTML acha o vídeo no script.
    (root / "script.html").write_text(
        '<html><head><title>Player</title></head><body><script>var player = {file: "/v.mp4"};</script></body></html>',
        encoding="utf-8",
    )
    (root / "empty.html").write_text("<html><title>vazio</title><body>nada</body></html>", encoding="utf-8")

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(root)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()

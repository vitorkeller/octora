import pytest
from fastapi.testclient import TestClient

from app.config import WEB_DIR
from app.main import app
from app.routes import pages

client = TestClient(app)

SETTINGS_TABS = ("appearance", "privacy", "advanced", "general", "terms", "credits")


@pytest.fixture
def fake_web(tmp_path, monkeypatch):
    """Um build mínimo: o backend só precisa servir o index.html (a interface é React)."""
    (tmp_path / "index.html").write_text('<!doctype html><title>octora</title><div id="root"></div>', encoding="utf-8")
    (tmp_path / "favicon.ico").write_bytes(b"\x00\x00\x01\x00")  # cabeçalho de um .ico
    monkeypatch.setattr(pages, "WEB_DIR", tmp_path)
    return tmp_path


def test_home_serves_the_react_index(fake_web):
    response = client.get("/")
    assert response.status_code == 200
    assert 'id="root"' in response.text
    assert response.headers["cache-control"] == "no-cache"


@pytest.mark.parametrize("path", ["/settings/", *[f"/settings/{tab}" for tab in SETTINGS_TABS]])
def test_settings_routes_serve_the_spa(fake_web, path):
    response = client.get(path)
    assert response.status_code == 200
    assert 'id="root"' in response.text


def test_settings_without_slash_redirects(fake_web):
    redirected = client.get("/settings", follow_redirects=False)
    assert redirected.status_code in (307, 308)
    assert redirected.headers["location"].endswith("/settings/")


def test_unknown_settings_tab_is_404_but_still_renders_the_app(fake_web):
    response = client.get("/settings/nao-existe")
    assert response.status_code == 404
    assert 'id="root"' in response.text  # o React mostra a página "não encontrada"
    assert client.get("/about").status_code == 404


def test_missing_build_returns_helpful_503(tmp_path, monkeypatch):
    monkeypatch.setattr(pages, "WEB_DIR", tmp_path / "nao-existe")
    response = client.get("/")
    assert response.status_code == 503
    assert "npm run build" in response.text


def test_favicon(fake_web):
    response = client.get("/favicon.ico")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/x-icon")


def test_health():
    assert client.get("/health").json() == {"status": "ok"}


def test_health_accepts_head_for_uptime_monitors():
    assert client.head("/health").status_code == 200


def test_unknown_file_token_returns_404():
    assert client.get("/file/nao-existe").status_code == 404


def test_api_routes_are_kept():
    paths = set(app.openapi()["paths"])
    assert {"/debug", "/download-stream", "/download", "/file/{token}", "/health"} <= paths


def test_api_accepts_the_new_mute_field():
    """O contrato do /download-stream continua o mesmo e aceita `mute` (formulário)."""
    schema = app.openapi()["components"]["schemas"]
    body = next(s for name, s in schema.items() if name.startswith("Body_") and "mute" in s.get("properties", {}))
    assert "filename_style" in body["properties"]


@pytest.mark.skipif(not (WEB_DIR / "assets").is_dir(), reason="build do frontend ausente")
def test_built_assets_are_served_with_long_cache():
    asset = next((WEB_DIR / "assets").glob("*.js"))
    response = client.get(f"/assets/{asset.name}")
    assert response.status_code == 200
    assert "immutable" in response.headers["cache-control"]

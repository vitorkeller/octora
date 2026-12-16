from app.services.images import extract_page_images

PAGE = "https://site.example/a/album"
HTML = """
<html><body>
  <video poster="/img/poster1.jpg"><source src="/m/v1.mp4"></video>
  <div><img class="img-front" width="844" height="1500" src="/img/one.jpg?v=1">
       <img class="img-back" width="844" height="1500" src="/img/one.jpg?v=1"></div>
  <img loading="lazy" width="844" height="1500" data-src="/img/two.png" src="/img/placeholder.gif">
  <img src="/img/poster1.jpg" width="640" height="360">
  <img src="/static/logo.png" width="400" height="100">
  <img src="/img/tiny.jpg" width="32" height="32">
  <img src="data:image/gif;base64,R0lGODlhAQABAAAAACw=">
  <a href="/full/three.jpg"><img src="/thumb/three.jpg" width="320" height="180"></a>
</body></html>
"""


def urls():
    return [i["url"] for i in extract_page_images(PAGE, HTML)["images"]]


def test_finds_only_content_images():
    found = urls()
    assert found == [
        "https://site.example/img/one.jpg?v=1",
        "https://site.example/img/two.png",
        "https://site.example/full/three.jpg",
    ]


def test_ignores_posters_logos_small_and_data_uris():
    stats = extract_page_images(PAGE, HTML)["stats"]
    assert stats["posters"] == 1 and stats["junk"] >= 1 and stats["small"] == 1 and stats["duplicates"] == 1


def test_empty_html():
    assert extract_page_images(PAGE, "")["images"] == []


def test_images_pointing_to_internal_addresses_are_not_downloaded(monkeypatch, tmp_path):
    """Regressão: o HTML da página é não confiável; um <img src="http://127.0.0.1/..."> virava SSRF."""
    from app.services import images
    from app.services.profiles import build_domain_profile

    html = '<html><body><img src="http://127.0.0.1:9/secret.jpg" width="800" height="600"></body></html>'
    monkeypatch.setattr(
        images, "fetch_text_detailed", lambda *a, **k: {"final_url": "http://93.184.216.34/", "text": html}
    )
    opened = []
    monkeypatch.setattr(images.yt_dlp, "YoutubeDL", lambda *a, **k: _FakeYDL(opened))

    profile = build_domain_profile("http://93.184.216.34/", "", True, "", "", use_aria2=False, use_impersonate=False)
    result = images.download_page_images(
        "http://93.184.216.34/", profile, "pagina", str(tmp_path / "img"), lambda _l: None
    )

    assert opened == [] and result["files"] == []
    assert result["failed"] and "não é público" in result["failed"][0]["error"]


class _FakeYDL:
    def __init__(self, opened):
        self._opened = opened

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def urlopen(self, request):
        self._opened.append(request)
        raise AssertionError("não deveria abrir conexão")

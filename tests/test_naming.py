from app.services.naming import build_download_stem, normalize_filename_style, quality_tag, site_label


def test_unknown_style_falls_back_to_classic():
    assert normalize_filename_style("nerdy") == "classic"
    assert normalize_filename_style(None) == "classic"
    assert normalize_filename_style(" Pretty ") == "pretty"


def test_styles_build_expected_names():
    tag = quality_tag({"resolution": "1920x1080", "vcodec": "h264"}, "youtube")
    assert tag == "1080p, h264, youtube"
    assert build_download_stem("classic", "Meu Vídeo", "Canal", tag) == "Meu Vídeo"
    assert build_download_stem("basic", "Meu Vídeo", "Canal", tag) == "Meu Vídeo - Canal"
    assert build_download_stem("pretty", "Meu Vídeo", "Canal", tag) == "Meu Vídeo - Canal (1080p, h264, youtube)"


def test_styles_skip_missing_parts():
    assert build_download_stem("basic", "Título", "") == "Título"
    assert build_download_stem("pretty", "Título", "", "") == "Título"
    assert quality_tag({"resolution": "unknown", "vcodec": "unknown"}) == ""


def test_number_part_goes_right_after_title():
    name = build_download_stem("pretty", "Álbum", "Autor", "720p", number_part=" - 02")
    assert name == "Álbum - 02 - Autor (720p)"


def test_unsafe_characters_are_removed_from_names():
    assert "/" not in build_download_stem("basic", "a/b:c*?", "x\\y")


def test_site_label_uses_extractor_or_host():
    assert site_label({"extractor_key": "Youtube"}) == "youtube"
    assert site_label({"extractor_key": "Generic", "webpage_url": "https://www.exemplo.com.br/v/1"}) == "exemplo.com.br"
    assert site_label({"extractor_key": "Html5MediaEmbed"}, "https://site.org/x") == "site.org"

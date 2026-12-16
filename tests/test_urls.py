from app.services.urls import media_identity, redact_url, same_site_host


def test_redact_url_masks_tokens_and_credentials():
    out = redact_url("https://user:pass@cdn.example/v.mp4?token=SECRET&id=7&sig=ABCDEF")
    assert "SECRET" not in out and "pass" not in out and "ABCDEF" not in out and "id=7" in out


def test_media_identity_ignores_query_and_scheme():
    assert media_identity("http://cdn.x/a.mp4?v=1") == media_identity("https://CDN.x/a.mp4?v=2")


def test_same_site_host_respects_subdomain_boundaries():
    assert same_site_host("www.site.com", "site.com")
    assert not same_site_host("site.com", "notsite.com")

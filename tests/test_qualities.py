from app.services.qualities import (
    analyze_videos,
    build_height_format_selector,
    dedupe_playlist_entries,
    extract_quality_options,
)


def video(url, *heights):
    """Entrada de vídeo no formato do yt-dlp (um formato por altura)."""
    return {
        "formats": [
            {"format_id": f"f{h}", "url": f"{url}?h={h}", "height": h, "vcodec": "avc1", "acodec": "aac"}
            for h in heights
        ]
    }


def test_dedupe_removes_same_media_listed_twice():
    a, b = video("https://cdn.x/a.mp4", 720), video("https://cdn.x/b.mp4", 720)
    unique, duplicates = dedupe_playlist_entries([a, b, dict(a), dict(b)])
    assert len(unique) == 2 and duplicates == 2


def test_analyze_videos_counts_occurrences_and_unique():
    a, b = video("https://cdn.x/a.mp4", 720), video("https://cdn.x/b.mp4", 720)
    info = analyze_videos({"entries": [a, b, dict(a), dict(b)]})
    assert (info["total_entries"], info["unique_count"], info["duplicates"], info["multi"]) == (4, 2, 2, True)


def test_single_video_listed_twice_is_not_multi():
    a = video("https://cdn.x/a.mp4", 720)
    info = analyze_videos({"entries": [a, dict(a)]})
    assert info["unique_count"] == 1 and info["multi"] is False


def test_multi_video_options_are_per_height_and_apply_to_all():
    entries = [
        video("https://cdn.x/a.mp4", 1080, 720),
        video("https://cdn.x/b.mp4", 480),
        video("https://cdn.x/c.mp4", 720),
    ]
    options = extract_quality_options({"entries": entries})
    assert [o["height"] for o in options] == [1080, 720, 480]
    assert "2 de 3 vídeos" in options[1]["label"]
    assert options[1]["value"] == build_height_format_selector(720)


def test_single_video_keeps_classic_options_with_format_id():
    options = extract_quality_options(video("https://cdn.x/a.mp4", 720, 480))
    assert [o["value"] for o in options] == ["f720", "f480"]


def test_height_selector_falls_back_to_closest():
    selector = build_height_format_selector(720)
    assert "height<=720" in selector and selector.endswith("/worst")


def test_video_only_format_label_says_audio_is_included_when_audio_track_exists():
    info = {
        "formats": [
            {"format_id": "137", "ext": "mp4", "height": 1080, "width": 1920, "vcodec": "avc1", "acodec": "none"},
            {"format_id": "140", "ext": "m4a", "vcodec": "none", "acodec": "mp4a.40.2"},
        ]
    }
    options = extract_quality_options(info)
    video = next(o for o in options if "(id: 137)" in o["label"])
    assert "sem áudio" not in video["label"]
    assert "áudio incluído" in video["label"]
    assert "137+bestaudio" in video["value"]


def test_video_only_format_label_says_no_audio_when_site_has_no_audio_track():
    info = {
        "formats": [{"format_id": "1", "ext": "mp4", "height": 480, "width": 854, "vcodec": "avc1", "acodec": "none"}]
    }
    options = extract_quality_options(info)
    assert "sem áudio" in options[0]["label"]


def test_tiers_default_to_best_reachable_level():
    from app.services.qualities import build_quality_tiers

    info = {"formats": [{"vcodec": "avc1", "height": 1744}, {"vcodec": "avc1", "height": 872}, {"vcodec": "none"}]}
    result = build_quality_tiers(info)
    labels = [t["label"] for t in result["tiers"]]
    assert labels == ["8K", "4K", "1440p", "1080p", "720p", "480p", "360p", "240p", "144p"]
    assert result["default"] == "4K"
    by_label = {t["label"]: t for t in result["tiers"]}
    assert not by_label["8K"]["available"]
    assert by_label["4K"]["available"] and by_label["4K"]["exact"]
    assert by_label["1080p"]["exact"] and not by_label["1440p"]["exact"]
    assert "height<=1080" in by_label["1080p"]["selector"]


def test_tiers_for_hd_video_and_unknown_heights():
    from app.services.qualities import build_quality_tiers

    hd = build_quality_tiers({"formats": [{"vcodec": "avc1", "height": 720}]})
    assert hd["default"] == "720p"
    assert [t["label"] for t in hd["tiers"] if t["available"]] == ["720p", "480p", "360p", "240p", "144p"]
    unknown = build_quality_tiers(None)
    assert unknown["default"] == "8K" and all(t["available"] for t in unknown["tiers"])


def test_subtitle_options_manual_and_original_auto():
    from app.services.qualities import extract_subtitle_options

    info = {
        "subtitles": {"pt": [{"url": "x"}], "en": [{"url": "x"}], "live_chat": [{"url": "x"}]},
        "automatic_captions": {"en-orig": [{"url": "x"}], "fr": [{"url": "x"}]},
    }
    assert extract_subtitle_options(info) == [
        {"lang": "en", "auto": False},
        {"lang": "pt", "auto": False},
        {"lang": "en-orig", "auto": True},
    ]
    assert extract_subtitle_options({}) == []

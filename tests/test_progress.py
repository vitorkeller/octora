from app.services.progress import ProgressTracker


def make(events, interval=0.0):
    return ProgressTracker("classic", events.append, interval=interval, clock=iter(range(1000)).__next__)


def hook(status="downloading", downloaded=0, total=None, name="v.f137.mp4", **info):
    return {
        "status": status,
        "downloaded_bytes": downloaded,
        "total_bytes": total,
        "filename": name,
        "info_dict": {"autonumber": 1, "title": "Meu vídeo", "ext": "mp4", **info},
    }


def test_reports_bytes_and_total_of_a_single_download():
    events: list[dict] = []
    make(events).update(hook(downloaded=500, total=1000))
    assert events[0]["type"] == "progress"
    assert (events[0]["downloaded_bytes"], events[0]["total_bytes"]) == (500, 1000)
    assert events[0]["filename"].endswith(".mp4")


def test_unknown_total_is_reported_as_none_for_the_indeterminate_bar():
    events: list[dict] = []
    make(events).update(hook(downloaded=500))
    assert events[0]["total_bytes"] is None


def test_video_and_audio_streams_add_up_and_the_bar_never_goes_back():
    """Vídeo e áudio são duas transferências: sem somar, a barra chegava a 100% e voltava a 0%."""
    events: list[dict] = []
    tracker = make(events)
    requested = [{"filesize": 800}, {"filesize": 200}]
    tracker.update(hook(downloaded=800, total=800, name="v.f137.mp4", requested_formats=requested))
    tracker.update(
        hook("finished", downloaded=800, total=800, name="v.f137.mp4", requested_formats=requested), force=True
    )
    tracker.update(hook(downloaded=50, total=200, name="v.f140.m4a", requested_formats=requested))
    values = [e["downloaded_bytes"] for e in events]
    assert values == sorted(values)  # nunca diminui
    assert events[-1]["downloaded_bytes"] == 850 and events[-1]["total_bytes"] == 1000


def test_updates_are_throttled_unless_forced():
    events: list[dict] = []
    ticks = iter([0.0, 0.05, 0.1, 0.5])
    tracker = ProgressTracker("classic", events.append, interval=0.2, clock=lambda: next(ticks))
    for n in range(3):
        tracker.update(hook(downloaded=n * 10, total=100))
    assert len(events) == 1  # os dois seguintes chegaram a menos de 0,2 s do primeiro
    tracker.update(hook(downloaded=90, total=100), force=True)
    assert len(events) == 2


def test_entry_key_uses_autonumber_then_the_file_name_suffix():
    assert ProgressTracker.entry_key({"info_dict": {"autonumber": 3}}) == 3
    assert ProgressTracker.entry_key({"filename": "/tmp/abc_07.mp4"}) == 7
    assert ProgressTracker.entry_key({}) == 1

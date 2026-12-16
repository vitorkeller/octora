import pytest

from app.services.limits import DownloadSlots, MediaLimitError, RateLimiter, check_duration


class FakeClock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_rate_limiter_blocks_after_the_limit_and_recovers_after_the_window():
    clock = FakeClock()
    limiter = RateLimiter(max_requests=2, window_seconds=60, clock=clock)
    assert limiter.allow("1.1.1.1") and limiter.allow("1.1.1.1")
    assert not limiter.allow("1.1.1.1")
    clock.now += 61
    assert limiter.allow("1.1.1.1")


def test_rate_limiter_counts_each_ip_separately():
    limiter = RateLimiter(max_requests=1, window_seconds=60, clock=FakeClock())
    assert limiter.allow("a") and limiter.allow("b")
    assert not limiter.allow("a")


def test_rate_limiter_refused_attempts_do_not_extend_the_block():
    clock = FakeClock()
    limiter = RateLimiter(max_requests=1, window_seconds=60, clock=clock)
    assert limiter.allow("a")
    for _ in range(10):
        clock.now += 5
        assert not limiter.allow("a")
    clock.now += 11  # 61 s desde o único acesso aceito
    assert limiter.allow("a")


def test_rate_limiter_forgets_idle_keys_so_memory_does_not_grow():
    clock = FakeClock()
    limiter = RateLimiter(max_requests=5, window_seconds=10, clock=clock)
    for i in range(300):
        limiter.allow(f"ip-{i}")
    clock.now += 60
    for _ in range(RateLimiter._SWEEP_EVERY):  # dispara a varredura periódica
        limiter.allow("active")
    assert set(limiter._hits) == {"active"}


def test_slots_are_limited_and_come_back_when_released():
    slots = DownloadSlots(2)
    first, second = slots.acquire(), slots.acquire()
    assert first and second and slots.acquire() is None  # não bloqueia: responde na hora
    first.release()
    assert slots.free == 1 and slots.acquire() is not None


def test_releasing_a_lease_twice_frees_only_one_slot():
    slots = DownloadSlots(1)
    lease = slots.acquire()
    lease.release()
    lease.release()  # a thread e o gerador SSE liberam a mesma vaga; a segunda chamada não pode duplicar
    assert slots.free == 1
    assert slots.acquire() is not None and slots.acquire() is None


@pytest.mark.parametrize("duration", [None, "", "abc", 0, 60, 14400])
def test_duration_within_the_limit_or_unknown_is_accepted(duration):
    check_duration({"duration": duration}, max_seconds=14400)


def test_duration_above_the_limit_is_refused_with_a_readable_message():
    with pytest.raises(MediaLimitError, match="limite deste servidor é 100 s"):
        check_duration({"duration": 101.5}, max_seconds=100)


def test_duration_check_ignores_missing_info():
    check_duration(None)
    check_duration({})

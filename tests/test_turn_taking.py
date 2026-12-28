import asyncio
from types import SimpleNamespace

import pytest

from core.turn_taking import ECHO, KEEP_BLOCKS, SLOW_DRAIN_S, USER, Floor, Hold

STEP = 1024 / 16000


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


def feed(hold, clock, voices):
    for n, voice in enumerate(voices):
        clock.now += STEP
        got = hold.feed(bytes([n % 256]), voice)
        if got:
            return got
    return ""


def test_floor_is_taken_while_the_user_talks_and_free_after_a_gap():
    clock = Clock()
    floor = Floor(clock)
    floor.hear(0.3)
    floor.hear(0.3)
    assert not floor.taken()
    floor.hear(0.3)
    assert floor.taken()
    clock.now += 0.4
    floor.hear(0.3)
    clock.now += 0.4
    assert floor.taken()
    clock.now += 0.3
    assert not floor.taken()


def test_steady_noise_does_not_hold_the_floor():
    clock = Clock()
    floor = Floor(clock)
    for _ in range(150):
        clock.now += STEP
        floor.hear(0.1)
    assert not floor.taken()
    for _ in range(4):
        floor.hear(0.4)
    assert floor.taken()


def test_voice_that_goes_on_in_silence_is_the_user_and_nothing_is_lost():
    clock = Clock()
    hold = Hold(clock)
    hold.begin([b"a", b"b"], 0.45)
    assert feed(hold, clock, [True] * 40) == USER
    kept = hold.take()
    assert kept[:3] == [b"a", b"b", b"\x00"] and len(kept) <= KEEP_BLOCKS
    hold.drop()
    assert not hold.active


def test_sound_that_dies_with_the_speaker_is_echo_and_waits_longer_each_time():
    clock = Clock()
    hold = Hold(clock)
    for pause in (1.0, 2.0, 3.0, 3.0):
        hold.begin([], 0.45)
        assert feed(hold, clock, [True] * 9 + [False] * 40) == ECHO
        assert not hold.active and not hold.ready()
        clock.now += pause - 0.01
        assert not hold.ready()
        clock.now += 0.02
        assert hold.ready()


def test_doubted_echo_gets_a_longer_wait():
    clock = Clock()
    hold = Hold(clock)
    hold.begin([], 0.45, slow=True)
    late = int((SLOW_DRAIN_S - 0.1) / STEP)
    assert feed(hold, clock, [True] * late + [False] * 40) == ECHO


def test_hold_without_microphone_ends_by_itself():
    clock = Clock()
    hold = Hold(clock)
    hold.begin([], 0.45)
    assert not hold.overdue()
    clock.now += 3
    assert hold.overdue() and not hold.active


def app(main, taken):
    a = main.JarvisLive.__new__(main.JarvisLive)
    a._cuts, a._is_speaking = 0, False
    a._hold = Hold()
    a._floor = SimpleNamespace(taken=lambda: taken[0])
    return a


def test_reply_waits_for_the_user_and_is_dropped_after_a_cut():
    main = pytest.importorskip("main")

    async def go():
        taken = [True]
        a = app(main, taken)
        turn = asyncio.create_task(a._my_turn())
        await asyncio.sleep(0.1)
        assert not turn.done()
        taken[0] = False
        assert await turn is True
        taken[0] = True
        turn = asyncio.create_task(a._my_turn())
        await asyncio.sleep(0.05)
        a._cuts += 1
        assert await turn is False

    asyncio.run(go())


def test_reply_does_not_wait_for_ever(monkeypatch):
    main = pytest.importorskip("main")
    monkeypatch.setattr(main, "_FLOOR_WAIT", 0.1)
    assert asyncio.run(app(main, [True])._my_turn()) is True


def test_speech_stands_still_while_the_voice_is_checked():
    main = pytest.importorskip("main")

    async def go():
        a = app(main, [False])
        a._is_speaking = True
        a._hold.begin([], 0.45)
        turn = asyncio.create_task(a._my_turn())
        await asyncio.sleep(0.1)
        assert not turn.done()
        a._hold.drop()
        assert await turn is True

    asyncio.run(go())


@pytest.mark.parametrize("auto", [False, True])
def test_reports_are_read_by_themselves_only_when_switched_on(monkeypatch, auto):
    main = pytest.importorskip("main")
    monkeypatch.delenv("VORTIS_REPORT_FORCE_PRESENT", raising=False)
    monkeypatch.setattr(main, "get_report_auto_read", lambda: auto)
    ticks = []
    a = main.JarvisLive.__new__(main.JarvisLive)
    a._reports = SimpleNamespace(tick=lambda force: ticks.append(force))
    a._report_tick(force=True)
    assert ticks == ([True] if auto else [])


def test_turn_end_waits_for_a_pause_by_default(monkeypatch):
    from memory import config_manager

    monkeypatch.setattr(config_manager, "load_api_keys", lambda: {})
    tuning = config_manager.get_turn_tuning()
    assert tuning["enabled"] and tuning["silence_ms"] >= 800 and tuning["end_sensitivity"] == "low"

import asyncio
import time
from unittest.mock import MagicMock

import numpy as np
import pytest

from core.voice_check import Room, Speech


def block(amp):
    return np.full((1024, 1), amp, dtype=np.int16)


def room(before, now, run=5):
    r = Room()
    for amp in [before] * 40 + [now] * run:
        r.hear(block(amp))
    return r.stands_out(run)


def test_own_echo_does_not_stand_out_and_a_person_does():
    assert not room(800, 800)
    assert not room(800, 1200)
    assert room(800, 2000)


def test_nothing_is_decided_before_the_room_is_known():
    r = Room()
    for amp in (10, 10, 3000, 3000, 3000, 3000, 3000):
        r.hear(block(amp))
    assert not r.stands_out(5)


def test_missing_detector_leaves_loudness_to_decide():
    assert Speech().heard([b"\0\0" * 1024])


def test_noise_is_not_speech():
    s = Speech()
    if not s.load():
        pytest.skip("no speech detector here")
    x = np.random.default_rng(0).normal(0, 4000, 8192).astype(np.int16)
    assert not s.heard([x.tobytes()])
    assert not s.heard([bytes(16384)])


def live(main, arrivals, done=True):
    j = MagicMock()
    j._cuts, j._play_cursor, j._is_speaking, j._hold.active = 0, 0.0, False, False
    j._out_latency = 0.3
    writes = []

    class Out:
        latency = 0.3

        def __init__(self, **kw):
            pass

        def start(self):
            pass

        def stop(self):
            pass

        close = stop

        def write(self, data):
            writes.append((time.monotonic(), len(data)))

    async def yes():
        return True

    async def go():
        j.audio_in_queue, j._turn_done_event = asyncio.Queue(), asyncio.Event()
        j._my_turn = yes
        j._start_buffer = lambda c: main.JarvisLive._start_buffer(j, c)
        task = asyncio.create_task(main.JarvisLive._play_audio(j))
        for wait, size in arrivals:
            await asyncio.sleep(wait)
            j.audio_in_queue.put_nowait(bytes(size))
        if done:
            j._turn_done_event.set()
        await asyncio.sleep(0.5)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    return j, writes, go, Out


@pytest.mark.parametrize("arrivals, first", [
    ([(0, 1920), (0.09, 9600), (0.01, 9600)], 7200),
    ([(0, 1920)], 1920),
])
def test_speech_starts_with_a_reserve(monkeypatch, arrivals, first):
    main = pytest.importorskip("main")
    j, writes, go, out = live(main, arrivals)
    monkeypatch.setattr(main.sd, "RawOutputStream", out)
    asyncio.run(go())
    assert writes and writes[0][1] >= first
    assert sum(n for _, n in writes) == sum(n for _, n in arrivals)


def test_a_lone_packet_is_not_kept_waiting(monkeypatch):
    main = pytest.importorskip("main")
    j, writes, go, out = live(main, [(0, 1920)], done=False)
    monkeypatch.setattr(main.sd, "RawOutputStream", out)
    asyncio.run(go())
    assert writes == [(writes[0][0], 1920)]


def test_the_interrupting_voice_does_not_become_the_room():
    from core.voice_check import LOUD_BLOCKS, Room

    room = Room()
    quiet, loud = np.full(1024, 300, np.int16), np.full(1024, 3000, np.int16)
    for _ in range(30):
        room.hear(quiet)
    for _ in range(LOUD_BLOCKS):
        room.hear(loud)
    assert room.stands_out(LOUD_BLOCKS)
    room.keep(LOUD_BLOCKS)
    for _ in range(20):
        room.hear(loud)
    room.restore()
    for _ in range(LOUD_BLOCKS):
        room.hear(loud)
    assert room.stands_out(LOUD_BLOCKS)


def test_a_gap_in_speech_makes_the_next_reserve_larger(monkeypatch):
    main = pytest.importorskip("main")
    quarter = 12000
    j, writes, go, out = live(main, [(0, quarter), (0.45, 1920), (0.05, 6000), (0.05, 9600), (0.01, 9600)], done=False)
    j.set_speaking = lambda on: setattr(j, "_is_speaking", on)
    monkeypatch.setattr(main.sd, "RawOutputStream", out)
    asyncio.run(go())
    assert j._reserve == 2
    assert writes[1][1] >= 14400

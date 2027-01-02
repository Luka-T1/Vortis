import asyncio
import time
from unittest.mock import MagicMock

import numpy as np
import pytest

from core import session_rules
from core.turn_taking import PROBE_REST_S, PROBES, Hold
from core.voice_check import Room


def play(monkeypatch, turn_done, wait):
    main = pytest.importorskip("main")
    j = MagicMock()
    j._cuts, j._play_cursor, j._is_speaking, j._hold.active = 0, 0.0, False, False
    j._out_latency = 0.3
    j.set_speaking = lambda v: setattr(j, "_is_speaking", v)

    async def yes():
        return True

    async def go():
        j.audio_in_queue, j._turn_done_event = asyncio.Queue(), asyncio.Event()
        j._my_turn = yes
        j._start_buffer = lambda c: main.JarvisLive._start_buffer(j, c)
        monkeypatch.setattr(main.sd, "RawOutputStream", lambda **kw: MagicMock(latency=0.3))
        task = asyncio.create_task(main.JarvisLive._play_audio(j))
        j.audio_in_queue.put_nowait(bytes(4800))
        end = time.monotonic() + 5
        while not j._is_speaking and time.monotonic() < end:
            await asyncio.sleep(0.01)
        assert j._is_speaking
        if turn_done:
            j._turn_done_event.set()
        end = time.monotonic() + wait
        while j._is_speaking and time.monotonic() < end:
            await asyncio.sleep(0.02)
        still = j._is_speaking
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return still

    return asyncio.run(go())


def test_microphone_opens_when_the_speech_ran_out_without_an_end(monkeypatch):
    assert play(monkeypatch, turn_done=False, wait=5) is False


def test_a_short_gap_does_not_end_the_speech(monkeypatch):
    assert play(monkeypatch, turn_done=False, wait=0.3) is True


def mic(monkeypatch, level, reliable=True):
    main = pytest.importorskip("main")
    got = {}

    class Mic:
        def __init__(self, **kw):
            got.update(kw)

        def __enter__(self):
            raise asyncio.CancelledError

        def __exit__(self, *a):
            return False

    monkeypatch.setattr(main.sd, "InputStream", Mic)
    monkeypatch.setattr(main.file_mic, "folder", lambda: None)
    monkeypatch.setattr(main.inputlock, "held", lambda: False)
    j = MagicMock()
    j._napping, j._wake_enabled, j._awake, j._is_speaking = False, False, True, True
    j._echo.is_user_speech.return_value = True
    j._echo.required_blocks, j._echo.reliable, j._echo.lag = 2, reliable, 0.0
    j._barge_run, j._barge_pre, j.ui.muted = 0, [], False
    j._hold, j._room, j._out_latency = Hold(), Room(), 0.2
    for _ in range(30):
        j._room.hear(np.full(1024, 900, dtype=np.int16))
    loop = MagicMock()

    async def grab():
        monkeypatch.setattr(main.asyncio, "get_event_loop", lambda: loop)
        try:
            await main.JarvisLive._listen_audio(j)
        except (asyncio.CancelledError, Exception):
            pass

    asyncio.run(grab())
    for _ in range(3):
        got["callback"](np.full((1024, 1), level, dtype=np.int16), 1024, None, None)
    return j, loop


def test_a_quiet_voice_over_the_answer_pauses_it_to_listen(monkeypatch):
    j, loop = mic(monkeypatch, 1000)
    assert j._hold.active
    assert not loop.call_soon_threadsafe.called


def test_an_unsure_echo_guard_does_not_pause_the_answer(monkeypatch):
    j, _ = mic(monkeypatch, 1000, reliable=False)
    assert not j._hold.active


def test_false_pauses_stop_and_are_allowed_again_later():
    now = [100.0]
    hold = Hold(lambda: now[0])
    for _ in range(PROBES):
        assert hold.may_probe()
        hold.begin([], 0.1)
        now[0] += 5
        assert hold.overdue()
        now[0] += 5
    assert not hold.may_probe()
    now[0] += PROBE_REST_S
    assert hold.may_probe()


def test_quiet_mode_set_twice_is_applied_once(monkeypatch, tmp_path):
    from plugins import session_rules as plugin

    monkeypatch.setattr(session_rules, "PATH", tmp_path / "rules.json")
    calls = []
    monkeypatch.setattr(session_rules, "_listeners", [lambda: calls.append(1)])
    plugin.run({"action": "quiet_on"})
    assert "already" in plugin.run({"action": "quiet_on"})
    assert len(calls) == 1
    plugin.run({"action": "quiet_off"})
    assert "already" in plugin.run({"action": "quiet_off"})
    assert len(calls) == 2


def test_quiet_mode_still_answers_and_unclear_speech_is_not_searched(monkeypatch, tmp_path):
    monkeypatch.setattr(session_rules, "PATH", tmp_path / "rules.json")
    session_rules.set_quiet(True)
    text = session_rules.block()
    assert "Still answer every question" in text
    assert "do not search" in text

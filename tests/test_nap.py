import asyncio
import threading
import time
from types import SimpleNamespace

import pytest

main = pytest.importorskip("main")
from core import power, sleep_mode  # noqa: E402
from gui import web_hud  # noqa: E402


def app(monkeypatch):
    calls = []
    j = main.JarvisLive.__new__(main.JarvisLive)
    j.ui = SimpleNamespace(muted=False, write_log=lambda t: None, set_state=lambda s: calls.append(s),
                           put_away=lambda: calls.append("hide"), present=lambda: calls.append("show"))
    j._gestures = SimpleNamespace(stop=lambda: calls.append("gestures off"), start=lambda: calls.append("gestures on"), _thread=None)
    j._napping = j._hibernating = False
    j._nap_notes, j._wake_enabled, j._awake, j._loop, j.session = [], False, True, None, object()
    j.said = []
    j.interrupt = lambda: None
    j.set_speaking = lambda v: None
    j._wait_spoken = lambda **k: None
    j._deliver_now = lambda text, timeout=0: j.said.append(text) or True
    j.request_reconnect = lambda **k: calls.append("live off")
    monkeypatch.setattr(sleep_mode, "unload_local_model", lambda: calls.append("models off"))
    monkeypatch.setattr(sleep_mode, "trim", lambda: None)
    return j, calls


def until(check):
    end = time.monotonic() + 4
    while not check() and time.monotonic() < end:
        time.sleep(0.02)
    assert check()


def test_sleep_closes_everything_and_waking_brings_it_back(monkeypatch):
    j, calls = app(monkeypatch)
    assert j.power_event(power.SLEEP, power.VOICE) == power.SLEEPING
    until(lambda: "models off" in calls)
    assert {"gestures off", "hide", "live off"} <= set(calls) and web_hud.BACKDROP.asleep
    assert "Idem na spavanje" in j.said[0]
    assert j.deliver_say("podsetnik 15 minuta") and len(j.said) == 1
    assert j._report_say("izvestaj", "p") is False
    j.power_event(power.WAKE, power.WAKE_WORD)
    until(lambda: len(j.said) == 3)
    assert not web_hud.BACKDROP.asleep and "gestures on" in calls and "show" in calls
    assert "Budan sam" in j.said[1] and j.said[2] == "podsetnik 15 minuta"


@pytest.mark.parametrize("deep, opened", [(False, 1), (True, 0)])
def test_microphone_is_open_only_in_light_sleep(monkeypatch, deep, opened):
    j, _ = app(monkeypatch)
    streams = []
    monkeypatch.setattr(main.file_mic, "folder", lambda: None)
    j._sleep_mic = lambda feed: streams.append("open") or SimpleNamespace(__exit__=lambda *a: streams.append("closed"))
    j._napping, j._nap_deep = True, deep

    async def go():
        async def wake():
            await asyncio.sleep(0.1)
            assert j.session is None
            j._napping = False
            j._nap_over.set()
        await asyncio.gather(j._hibernate(), wake())
    asyncio.run(go())
    assert streams == ["open", "closed"] * opened and not j._hibernating


def test_auto_sleep_waits_while_speaking(monkeypatch):
    j, _ = app(monkeypatch)
    j._phone_active, j._is_speaking = False, True
    j._last_user_speech = time.monotonic() - 900
    assert j._idle_for() < 1
    j._is_speaking = False
    j._idle_floor = 0
    assert j._idle_for() > 800

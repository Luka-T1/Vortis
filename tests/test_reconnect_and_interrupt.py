import asyncio
import contextlib
import sys
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest


class Stop(BaseException):
    pass


def reply(data=None, heard="", said="", done=False):
    def text(t):
        return SimpleNamespace(text=t) if t else None

    content = SimpleNamespace(interrupted=False, turn_complete=done, input_transcription=text(heard),
                              output_transcription=text(said)) if heard or said or done else None
    return SimpleNamespace(data=data, server_content=content, tool_call=None, go_away=None,
                           session_resumption_update=None, usage_metadata=None, tool_call_cancellation=None)


def listen(main, steps):
    async def go():
        j = MagicMock()
        j._napping, j._goaway_by, j._engine, j._dashboard = False, None, None, None
        j._interrupted, j._interrupted_until, j._cuts = False, float("inf"), 0
        j._turn_open = False
        j._basics.stale = j._vision_close_pending = False
        j._own_voice.return_value = False
        j._voice_turn.sound.return_value = j._voice_turn.said.return_value = True
        j._voice_turn.complete.return_value = ("", [], [])
        j._session_log, j._asst_name, j._last_out_logged = [], "Vortis", ""
        j.audio_in_queue = asyncio.Queue()

        async def receive():
            for step in steps:
                if step == "interrupt":
                    main.JarvisLive.interrupt(j)
                else:
                    yield step
            raise asyncio.CancelledError

        j.session.receive = receive
        with contextlib.suppress(asyncio.CancelledError):
            await main.JarvisLive._receive_audio(j)
        return j

    return asyncio.run(go())


SOUND = b"\0" * 2400


@pytest.fixture
def main(monkeypatch):
    main = pytest.importorskip("main")
    monkeypatch.setattr(main, "_recall_add", lambda *a: None)
    return main


def test_interrupt_while_idle_does_not_silence_the_next_answer(main):
    j = listen(main, ["interrupt", reply(SOUND), reply(said="Here is the answer."), reply(done=True)])
    assert j.audio_in_queue.qsize() == 1
    assert j._session_log == ["Vortis: Here is the answer."]


def test_interrupt_after_the_turn_ended_does_not_silence_the_next_answer(main):
    j = listen(main, [reply(SOUND), reply(done=True), "interrupt", reply(SOUND), reply(SOUND), reply(done=True)])
    assert j.audio_in_queue.qsize() == 2


def test_interrupt_mid_answer_still_drops_the_rest_of_it(main):
    j = listen(main, [reply(heard="tell me"), reply(SOUND), "interrupt", reply(SOUND), reply(done=True),
                      reply(SOUND), reply(SOUND), reply(done=True)])
    assert j.audio_in_queue.qsize() == 2 and j._interrupted is False


def run_loop(main, monkeypatch, failures, waits):
    slept, asked = [], []
    monkeypatch.setitem(sys.modules, "dashboard.server", None)
    monkeypatch.setattr(main._gemini, "note_live_failure", lambda *a: False)
    monkeypatch.setattr(main.audio_devices, "prefetch", lambda: None)
    monkeypatch.setattr(main.confirm_gate, "bind", lambda **k: None)
    monkeypatch.setattr(main, "set_trim_notifier", lambda f: None)
    monkeypatch.setattr(main.outbox, "bind", lambda f: None)
    left = list(failures)
    j = MagicMock()
    j._napping, j._resume_handle, j._dashboard, j._session_log = False, None, None, []
    j._tuned_live = j._enhanced_live = False
    j._conn_backoff = 3

    def caps():
        asked.append(threading.current_thread())
        return {}

    @contextlib.asynccontextmanager
    async def session(*a):
        raise left.pop(0)
        yield

    async def watch():
        pass

    async def sleep(seconds, *a):
        slept.append(seconds)
        if len(slept) == waits:
            raise Stop

    j._resolve_engine_caps, j._open_session, j._watch_answers = caps, session, watch
    monkeypatch.setattr(main.asyncio, "sleep", sleep)
    loop = asyncio.new_event_loop()
    try:
        with pytest.raises(Stop):
            loop.run_until_complete(main.JarvisLive.run(j))
    finally:
        loop.close()
    return slept, asked


def test_network_loss_after_a_voluntary_reconnect_waits_between_tries(main, monkeypatch):
    lost = [OSError("[Errno 11001] getaddrinfo failed") for _ in range(6)]
    slept, _ = run_loop(main, monkeypatch, [main._ReconnectSignal(keep_context=True), *lost], 6)
    assert slept == [3, 6, 12, 24, 48, 60]


def test_engine_check_does_not_run_on_the_event_loop(main, monkeypatch):
    _, asked = run_loop(main, monkeypatch, [OSError("timed out")], 1)
    assert asked and threading.main_thread() not in asked

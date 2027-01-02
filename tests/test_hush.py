import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core.hush import HOLD_S, Hush, is_stop


@pytest.mark.parametrize("said", ["stop", "Stani.", "Dosta!", "Vortis, stani", "ćuti", "tišina molim te", "prestani da pričaš",
                                  "stop stop stop", "Стани", "ok stop, stani", "shut up", "stop talking", "That's enough", "dosta je", "zaustavi se"])
def test_a_plain_stop_is_recognised(said):
    assert is_stop(said)


@pytest.mark.parametrize("said", ["zaustavi muziku", "stani na tri", "stop the music", "koliko je sati", "", "Vortis", "nemoj da zaboraviš",
                                  "prekini vezu sa telefonom", "dosta mi je ovog projekta, otvori drugi", "gde da stanem"])
def test_other_sentences_are_not(said):
    assert not is_stop(said)


def clocked():
    now = {"t": 100.0}
    return now, Hush(lambda: now["t"])


def test_quiet_lasts_until_the_next_request_or_the_limit():
    now, h = clocked()
    h.start(speaking=True)
    assert h.on() and h.refuses_tools()
    assert h.end() and not h.on() and not h.refuses_tools() and not h.end()
    h.start()
    now["t"] += HOLD_S + 1
    assert not h.on()


def test_tools_still_run_when_nothing_was_being_said():
    now, h = clocked()
    h.start(speaking=False)
    assert h.on() and not h.refuses_tools()
    h.end()
    h.quiet()
    now["t"] += 1
    h.start(speaking=False)
    assert h.refuses_tools()


def test_a_word_that_arrives_in_pieces():
    now, h = clocked()
    assert not h.heard(" Sta")
    assert h.heard("ni")
    h.start()
    assert h.heard(".", replied_at=101.0)
    now["t"] += 5
    assert not h.heard("koliko je sati")


def test_a_stop_after_an_earlier_question_counts():
    _, h = clocked()
    assert not h.heard("objasni mi integrale", 90.0)
    assert h.heard("stani", 101.0)


def response(**kw):
    base = dict(data=None, tool_call=None, server_content=None, session_resumption_update=None, go_away=None)
    return SimpleNamespace(**{**base, **kw})


def content(heard="", said="", done=False, cut=False):
    return SimpleNamespace(interrupted=cut, turn_complete=done,
                           input_transcription=SimpleNamespace(text=heard) if heard else None,
                           output_transcription=SimpleNamespace(text=said) if said else None)


def talk(responses, speaking=True):
    main = pytest.importorskip("main")
    j = main.JarvisLive.__new__(main.JarvisLive)
    sent, played, ran = [], [], []

    class Session:
        async def receive(self):
            for r in responses:
                yield r
            raise asyncio.CancelledError

        async def send_tool_response(self, function_responses):
            sent.extend(function_responses)

    async def execute(fc):
        ran.append(fc.name)
        return SimpleNamespace(id=fc.id, response={"result": "ok"})

    async def no_image():
        return False

    async def go():
        j.ui, j.session, j._loop = MagicMock(muted=False), Session(), asyncio.get_running_loop()
        j._basics, j._reports, j._hold, j._visemes = MagicMock(stale=False), MagicMock(), MagicMock(), MagicMock()
        j._voice_turn = MagicMock()
        j._voice_turn.complete.return_value = ("", [], [])
        j._voice_turn.tool_reply.return_value = None
        j._self_echo, j._heard, j._nap_voice, j._echo = MagicMock(), MagicMock(), MagicMock(), MagicMock(lag=0.0)
        j._own_voice = lambda raw: False
        j._hush, j._engine, j._dashboard, j._session_log = Hush(), None, None, []
        j._speaking_lock, j._is_speaking, j._out_latency, j._tail_until = threading.Lock(), speaking, 0.0, 0.0
        j._interrupted, j._interrupted_until, j._cuts, j._napping = False, 0.0, 0, False
        j._turn_open, j._resume_handle, j._goaway_by, j._last_reply_at, j._rx_deadline = False, None, None, 0.0, None
        j._vision_close_pending, j._vision_busy, j._last_out_logged, j._last_user_speech = False, False, "", 0.0
        j._asst_name, j._tool_jobs, j._tasks = "Vortis", {}, set()
        j.audio_in_queue, j._turn_done_event = asyncio.Queue(), asyncio.Event()
        j._execute_tool, j._flush_pending_vision = execute, no_image
        with pytest.raises(asyncio.CancelledError):
            await j._receive_audio()
        while not j.audio_in_queue.empty():
            played.append(j.audio_in_queue.get_nowait())

    asyncio.run(go())
    return j, played, ran, sent


def call(name):
    return response(tool_call=SimpleNamespace(function_calls=[SimpleNamespace(id="1", name=name, args={})]))


def test_nothing_is_said_or_done_after_a_spoken_stop():
    j, played, ran, sent = talk([response(data=b"a" * 100), response(server_content=content(heard="stani")), call("computer_settings"),
                                 response(data=b"b" * 100), response(server_content=content(said="Zaustavio sam medije.")),
                                 response(server_content=content(done=True)), response(data=b"c" * 100)])
    assert played == [] and ran == [] and sent[0].response["silent"] and j._hush.on()
    assert not any("Zaustavio" in str(c) for c in j.ui.write_log.call_args_list)


def test_the_next_request_is_answered():
    j, played, ran, _ = talk([response(server_content=content(heard="stani")), response(server_content=content(done=True)),
                              response(server_content=content(heard="otvori beleške")), call("open_app"), response(data=b"d" * 100)])
    assert played == [b"d" * 100] and ran == ["open_app"] and not j._hush.on()


def test_a_stop_that_continues_into_a_request_is_that_request():
    _, played, _, _ = talk([response(server_content=content(heard="zaustavi se")), response(server_content=content(heard=" kad završiš muziku")),
                            response(data=b"e" * 100)])
    assert played == [b"e" * 100]


def test_unasked_speech_waits_and_what_was_queued_is_dropped():
    main = pytest.importorskip("main")
    j = MagicMock()
    j._napping, j._test_running, j._to_say, j._is_speaking = False, False, ["old"], False
    j._hush = Hush()
    j._is_hushed = lambda: main.JarvisLive._is_hushed(j)
    main.JarvisLive._go_quiet(j, "hand")
    assert j._to_say == [] and j._is_hushed()
    main.JarvisLive.plugin_say(j, "say something")
    assert main.JarvisLive.deliver_say(j, "another") is True
    assert [c.args[0] for c in j._say_later.call_args_list] == ["say something", "another"]
    j._deliver_now.assert_not_called()


def test_a_typed_stop_is_not_sent_to_the_model():
    main = pytest.importorskip("main")
    j = MagicMock(_wake_enabled=False)
    main.JarvisLive._on_text_command(j, "stani")
    j._go_quiet.assert_called_once()
    j._basics.submit.assert_not_called()

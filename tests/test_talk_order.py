import asyncio
import threading
import time
from types import SimpleNamespace

import pytest

main = pytest.importorskip("main")


def app(**kw):
    now = time.monotonic()
    a = main.JarvisLive.__new__(main.JarvisLive)
    a._floor, a._hold = SimpleNamespace(taken=lambda: False), SimpleNamespace(active=False)
    a._reports = SimpleNamespace(busy=lambda: False)
    a._is_speaking, a._tool_job, a._rx_deadline = False, None, None
    a._last_user_speech, a._last_reply_at = now - 60, now - 50
    for key, value in kw.items():
        setattr(a, key, value)
    return a


def test_free_only_when_nothing_is_going_on():
    now = time.monotonic()
    assert app()._talk_free()
    for busy in (dict(_is_speaking=True), dict(_tool_job=object()), dict(_rx_deadline=now + 5),
                 dict(_floor=SimpleNamespace(taken=lambda: True)), dict(_hold=SimpleNamespace(active=True)),
                 dict(_reports=SimpleNamespace(busy=lambda: True)), dict(_last_reply_at=now),
                 dict(_last_user_speech=now), dict(_last_user_speech=now - 10)):
        assert not app(**busy)._talk_free(), busy


def test_an_unanswered_question_does_not_block_for_ever():
    assert app(_last_user_speech=time.monotonic() - main._REPLY_DUE - 1)._talk_free()


def test_notice_waits_until_the_answer_is_over():
    a = app(_is_speaking=True, session=object(), _napping=False)
    said = []
    a._deliver_now = lambda text, timeout: said.append(text) or True
    t = threading.Thread(target=a.deliver_say, args=("poruka",), daemon=True)
    t.start()
    time.sleep(0.3)
    assert not said
    a._is_speaking = False
    t.join(3)
    assert said == ["poruka"]


def test_text_is_not_sent_over_speech():
    async def go():
        a = app(_is_speaking=True)
        task = asyncio.create_task(a._wait_floor(5))
        await asyncio.sleep(0.15)
        assert not task.done()
        a._is_speaking = False
        await asyncio.wait_for(task, 1)

    asyncio.run(go())


def test_notice_does_not_run_out_of_patience_while_a_report_is_read(monkeypatch):
    monkeypatch.setattr(main, "_TURN_WAIT", 0.2)
    reports = SimpleNamespace(reading=True, busy=lambda: reports.reading)
    a = app(_reports=reports, session=object(), _napping=False)
    said = []
    a._deliver_now = lambda text, timeout: said.append(text) or True
    t = threading.Thread(target=a.deliver_say, args=("poruka",), daemon=True)
    t.start()
    time.sleep(0.6)
    assert not said
    reports.reading = False
    t.join(3)
    assert said == ["poruka"]


def test_notices_wait_in_line_without_holding_the_caller():
    a = app(session=object(), _napping=False)
    said, go = [], threading.Event()
    a.deliver_say = lambda text: go.wait(3) and said.append(text)
    began = time.monotonic()
    for text in ("prva", "druga", "treća"):
        a._say_later(text)
    assert time.monotonic() - began < 1 and not said
    go.set()
    end = time.monotonic() + 3
    while a._to_say is not None and time.monotonic() < end:
        time.sleep(0.02)
    assert said == ["prva", "druga", "treća"]

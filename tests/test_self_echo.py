import asyncio
from unittest.mock import MagicMock

import numpy as np
import pytest

from core import report_reader as rr
from core.echo import EchoGuard
from core.turn_taking import Hold
from core.voice_check import Room
from core.self_echo import BURST, PAUSE_S, SelfEcho
from tests.test_echo_cap import BLOCK, RATE, level, voice

SPOKEN = "Konkursi: letnje škole za studente su otvorene do marta."


def guard(at=100.0):
    now = [at]
    return SelfEcho(clock=lambda: now[0]), now


@pytest.mark.parametrize("heard", ["konkursi", "concurso", "concursillo", "конкурс", "škole za", "Konkursi. Konkursi"])
def test_misheard_own_words_pause_the_interruption(heard):
    echo, now = guard()
    echo.said(SPOKEN)
    echo.barged()
    assert echo.heard(heard)
    assert not echo.allowed()
    now[0] += PAUSE_S
    assert echo.allowed()


@pytest.mark.parametrize("heard", ["kakvo je vreme sutra", "pošalji poruku", "da", "stani"])
def test_what_the_user_says_is_kept(heard):
    echo, _ = guard()
    echo.said(SPOKEN)
    echo.barged()
    assert not echo.heard(heard)
    assert echo.allowed()


def test_repeating_a_word_without_an_interruption_is_the_user():
    echo, now = guard()
    echo.said(SPOKEN)
    assert not echo.heard("konkursi")
    echo.barged()
    now[0] += 9
    assert not echo.heard("konkursi")


def test_a_burst_of_interruptions_pauses_them():
    echo, _ = guard()
    for _ in range(BURST):
        assert echo.allowed()
        echo.barged()
    assert not echo.allowed()


def reader(tmp_path, say):
    r = rr.Reader(say, lambda: None, lambda: True, lambda: True, lambda: True, store=rr.Store(tmp_path), delay=0.0,
                  background=False)
    r.offer({"id": "x"}, "## Za izgovor\nVesti: prva vest.\nHakatoni: druga stvar.\nKonkursi: treća stvar.\n")
    return r


def test_a_cut_report_stops_is_not_read_and_resumes_from_the_same_part(tmp_path):
    said = []

    def say(text, prompt):
        said.append(text)
        if len(said) == 2:
            assert r.cut(resumable=True)
        return True

    r = reader(tmp_path, say)
    report = r.store.report("x")
    assert len(report.chunks) == 3
    r.start(report, 0)
    assert len(said) == 2
    assert r.store.load()["reports"]["x"]["state"] == rr.PARTIAL
    assert not r.tick(force=True)
    assert r.was_cut() and r.resume()
    assert said[2:] == [c.text for c in report.chunks[1:]]
    assert r.store.load()["reports"]["x"]["state"] == rr.READ
    assert not r.resume()


def test_a_report_stopped_by_hand_never_resumes(tmp_path):
    def say(text, prompt):
        assert r.cut(resumable=True)
        return True

    r = reader(tmp_path, say)
    r.start(r.store.report("x"), 0)
    assert r.was_cut()
    assert not r.cut()
    assert not r.was_cut() and not r.resume()


def test_a_cut_report_expires_and_the_stop_command_counts_it(tmp_path):
    r = reader(tmp_path, lambda text, prompt: r.cut(resumable=True))
    now = [100.0]
    r.clock = lambda: now[0]
    r.start(r.store.report("x"), 0)
    now[0] += rr.RESUME_S + 1
    assert not r.resume()
    r.start(r.store.report("x"), 0)
    assert r.halt()
    assert not r.resume()


def test_a_failed_state_write_does_not_stop_the_interruption(tmp_path, monkeypatch):
    def broken(*a):
        raise PermissionError("busy")

    def say(text, prompt):
        monkeypatch.setattr(rr.os, "replace", broken)
        return r.cut()

    r = reader(tmp_path, say)
    r.start(r.store.report("x"), 0)
    assert not r.reading


@pytest.mark.parametrize("heard", ["Šta je hakaton", "Do kada traju prijave", "Koliko članova može da ima tim"])
def test_questions_about_the_report_are_kept(heard):
    echo, _ = guard()
    echo.said("Hakaton počinje u martu. Prijave traju do petka. Tim može da ima četiri člana.")
    echo.barged()
    assert not echo.heard(heard)


def test_words_after_an_echo_are_kept():
    echo, _ = guard()
    echo.said(SPOKEN)
    echo.barged()
    assert echo.heard("konkursi")
    assert not echo.heard(" kakvo je")
    assert not echo.heard(" vreme")


@pytest.mark.parametrize("parts", [("Pre", "kini"), ("Sta", "ni"), ("Dos", "ta")])
def test_a_stop_word_in_pieces_never_resumes(parts):
    main = pytest.importorskip("main")
    j = assistant(main)
    j._self_echo.said("pre sta dos")
    for part in parts:
        assert not main.JarvisLive._own_voice(j, part)
    assert not j._reports.resume.called


def assistant(main):
    j = MagicMock()
    j._self_echo, _ = guard()
    j._self_echo.said(SPOKEN)
    j._self_echo.barged()
    j._reports.was_cut.return_value = True
    return j


def test_own_voice_resumes_the_report_and_commands_still_win():
    main = pytest.importorskip("main")
    j = assistant(main)
    assert main.JarvisLive._own_voice(j, "concurso")
    assert j._reports.resume.called and j.interrupt.called
    j = assistant(main)
    j._self_echo.said("zaustavi")
    assert not main.JarvisLive._own_voice(j, "zaustavi")
    assert not j._reports.resume.called


def test_stop_button_and_voice_both_cut_the_report():
    main = pytest.importorskip("main")
    for method in ("_stop_by_hand", "_bargein"):
        j = MagicMock()
        j._barge_pre = []
        j._go_quiet = lambda why, j=j: main.JarvisLive._go_quiet(j, why)
        getattr(main.JarvisLive, method)(j)
        assert j._reports.cut.called and j.interrupt.called


@pytest.mark.parametrize("paused", [False, True])
def test_paused_interruption_never_fires(monkeypatch, paused):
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
    j._echo.required_blocks = 2
    j._barge_run, j._barge_pre, j.ui.muted = 0, [], False
    j._hold = Hold()
    j._out_latency, j._echo.lag = 0.2, 0.0
    j._room, j._speech = Room(), MagicMock()
    j._speech.heard.return_value = True
    for _ in range(30):
        j._room.hear(np.full(1024, 900, dtype=np.int16))
    j._self_echo, _ = guard()
    if paused:
        j._self_echo.pause()
    loop = MagicMock()

    async def grab():
        monkeypatch.setattr(main.asyncio, "get_event_loop", lambda: loop)
        try:
            await main.JarvisLive._listen_audio(j)
        except (asyncio.CancelledError, Exception):
            pass

    asyncio.run(grab())
    for _ in range(4):
        got["callback"](np.full((1024, 1), 9000, dtype=np.int16), 1024, None, None)
    assert loop.call_soon_threadsafe.called is not paused
    assert j._hold.active is paused


def play(delay, gain=0.4, user_at=None):
    ours = voice(14, 120, 1)
    shift = int(delay * RATE)
    mic = np.concatenate([np.zeros(shift), ours])[:len(ours)] * gain + np.random.default_rng(0).normal(0, 12, len(ours))
    if user_at:
        theirs = voice(1.2, 210, 2)
        at = int(user_at * RATE)
        mic[at:at + len(theirs)] += theirs
    g, run, best = EchoGuard(), 0, 0
    for b in range(0, len(ours) - BLOCK, BLOCK):
        t = 50 + b / RATE
        out, heard = ours[b:b + BLOCK].astype(np.int16), np.clip(mic[b:b + BLOCK], -32768, 32767).astype(np.int16)
        g.note_output(out, RATE, level(out), t)
        run = run + 1 if g.is_user_speech(heard, RATE, level(heard), t) else 0
        best = max(best, run)
    return g, best


@pytest.mark.parametrize("delay", [0.2, 0.8, 1.2, 1.7, 2.3])
def test_late_echo_never_interrupts_and_its_delay_is_measured(delay):
    g, best = play(delay)
    assert best < g.required_blocks
    assert g.measure_lag() == pytest.approx(delay, abs=0.15)


@pytest.mark.parametrize("delay", [0.2, 1.2, 2.3])
def test_the_user_is_still_heard_over_a_late_echo(delay):
    g, best = play(delay, user_at=9)
    assert best >= g.required_blocks


def test_no_echo_gives_no_delay():
    g, _ = play(0.2, gain=0.0)
    assert g.measure_lag() is None and g.lag == 0.0


def test_headphones_are_recognised_and_the_user_is_heard():
    g, best = play(0.2, gain=0.0, user_at=9)
    assert best >= g.required_blocks


@pytest.mark.parametrize("times", [(1.5, 6, 10), (4, 8, 11)])
def test_headphone_user_who_speaks_early_is_still_heard_later(times):
    ours = voice(14, 120, 1)
    mic = np.random.default_rng(0).normal(0, 12, len(ours))
    theirs = voice(1.2, 210, 2)
    for at in times:
        mic[int(at * RATE):int(at * RATE) + len(theirs)] += theirs
    g, run, hits = EchoGuard(), 0, set()
    for b in range(0, len(ours) - BLOCK, BLOCK):
        t = b / RATE
        out, heard = ours[b:b + BLOCK].astype(np.int16), np.clip(mic[b:b + BLOCK], -32768, 32767).astype(np.int16)
        g.note_output(out, RATE, level(out), 50 + t)
        run = run + 1 if g.is_user_speech(heard, RATE, level(heard), 50 + t) else 0
        if run >= g.required_blocks:
            hits |= {at for at in times if at <= t <= at + 1.5}
    assert set(times[1:]) <= hits

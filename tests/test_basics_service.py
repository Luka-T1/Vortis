import time

import pytest

from core import dryrun
from core.basics import answers, local, plain, service
from core.basics.match import match


class Desk:
    def __init__(self, live=True):
        self.shown, self.said, self.sent, self.acted = [], [], [], []
        self.live, self.now = live, 0.0
        self.basics = service.Basics(lambda q, t, s: self.shown.append((t, s)), self.said.append, self.send,
                                     self.act, clock=lambda: self.now)

    def send(self, text):
        self.sent.append(text)
        return self.live

    def act(self, name, args):
        self.acted.append((name, args))
        return "status=done"

    def settle(self):
        for _ in range(200):
            if self.shown:
                return
            time.sleep(0.01)


@pytest.fixture(autouse=True)
def quiet(monkeypatch):
    monkeypatch.setattr(answers, "READERS", {**answers.READERS, "clock": lambda a: "Sada je 10:07, ser.",
                                             "health": lambda a: "Sistem je u redu, ser."})
    monkeypatch.setattr(service, "side_answer", lambda text: ("", "429 RESOURCE_EXHAUSTED"))


def test_a_known_question_is_answered_without_a_session_or_a_model():
    desk = Desk(live=False)
    desk.basics.handle("proveri sistemske parametre")
    assert desk.shown == [("Sistem je u redu, ser.", service.LOCAL)]
    assert desk.said == ["Sistem je u redu, ser."] and desk.sent == []


def test_anything_else_goes_to_the_session():
    desk = Desk()
    desk.basics.handle("napiši esej o procesorima")
    assert desk.sent == ["napiši esej o procesorima"] and desk.shown == []


def test_without_a_session_the_user_still_gets_a_sentence():
    desk = Desk(live=False)
    desk.basics.handle("napiši esej o procesorima")
    text, source = desk.shown[0]
    assert source == service.SORRY and text.startswith("Ne mogu sada, ser, evo zašto: ") and "429" not in text


def test_silence_of_the_model_ends_in_an_answer_and_the_late_one_is_dropped():
    desk = Desk()
    desk.basics.handle("napiši esej o procesorima")
    desk.now = service.LIVE_WAIT_S - 0.1
    assert desk.basics.overdue() == ""
    desk.now = service.LIVE_WAIT_S + 0.1
    desk.basics.tick()
    desk.settle()
    assert desk.basics.stale and desk.shown[0][1] == service.SORRY
    desk.now += service.STALE_S + 1
    desk.basics.tick()
    assert not desk.basics.stale


def test_a_running_tool_is_not_silence():
    desk = Desk()
    desk.basics.expect("nađi let", 5.0)
    desk.basics.tool(1)
    desk.now = 60.0
    assert desk.basics.overdue() == ""
    desk.basics.tool(-1)
    desk.now = 64.0
    assert desk.basics.overdue() == ""
    desk.now = 66.0
    assert desk.basics.overdue() == "nađi let"


def test_a_broken_reader_falls_through_to_the_model(monkeypatch):
    def broken(args):
        raise OSError("boom")

    monkeypatch.setitem(answers.READERS, "clock", broken)
    desk = Desk()
    desk.basics.handle("koliko je sati")
    assert desk.sent == ["koliko je sati"]


def test_opening_a_program_goes_through_the_tool_and_is_told_honestly():
    desk = Desk()
    desk.basics.handle("otvori Notepad")
    assert desk.acted[0][0] == "open_app" and desk.shown[0][0].startswith("Otvoreno je:")
    assert "Nisam uspeo" in service.opened("X", "status=failed")
    assert "nisam potvrdio" in service.opened("X", "launched")


def test_a_dry_run_says_what_it_would_do():
    hit = match("otvori Notepad")
    assert service.acted(hit, dryrun.NOTE).startswith("Proba: otvorio bih")


def test_a_long_answer_is_spoken_short_and_shown_whole():
    long = " ".join(["Ovo je rečenica."] * 60)
    assert len(service.shorten(long)) < 480 and service.shorten(long).endswith("Ostalo je na ekranu, ser.")


def test_the_session_hears_what_was_already_answered_once():
    desk = Desk()
    desk.basics.handle("koliko je sati")
    desk.basics.handle("a zašto")
    assert "Sada je 10:07" in desk.sent[0] and desk.sent[0].endswith("a zašto")
    assert desk.basics.context() == ""


def test_the_local_model_answers_simple_questions_first_marked_as_unchecked(monkeypatch):
    asked, warmed = [], []
    monkeypatch.setattr(local, "FIRST", True)
    monkeypatch.setattr(local, "ask", lambda *a, **k: asked.append(a) or "Pariz.")
    monkeypatch.setattr(local, "warm", lambda *a: warmed.append(1))
    monkeypatch.setattr(local, "loaded", lambda: "")
    desk = Desk()
    desk.basics.handle("koji je glavni grad Francuske")
    assert asked == [] and warmed == [1]                      # not ready: online answers, the model is woken for next time
    monkeypatch.setattr(local, "loaded", lambda: "qwen3.5:4b")
    desk.basics.handle("koji je glavni grad Francuske")
    assert len(asked) == 1 and any(local.FIRST_NOTE + "Pariz." in str(x) for x in desk.shown + desk.sent + desk.said)


def test_when_the_local_model_has_nothing_the_main_model_gets_the_question(monkeypatch):
    monkeypatch.setattr(local, "FIRST", True)
    monkeypatch.setattr(local, "loaded", lambda: "qwen3.5:4b")
    monkeypatch.setattr(local, "ask", lambda *a, **k: "")
    desk = Desk()
    desk.basics.handle("koji je glavni grad Francuske")
    assert any("glavni grad Francuske" in str(x) for x in desk.sent)


def test_the_local_model_is_never_asked_about_the_user(monkeypatch):
    asked = []
    monkeypatch.setattr(local, "ask", lambda *a, **k: asked.append(a) or "x")
    assert local.suits("koji je glavni grad Francuske")
    for text in ("ko je predsednik Srbije", "koje su moje obaveze", "koliko je sati leta do Tokija",
                 "kolika je cena goriva danas", "koji je rezultat utakmice", "otvori Notepad"):
        assert not local.suits(text)


def test_a_local_answer_is_marked_as_unchecked(monkeypatch):
    monkeypatch.undo()
    from core import models

    class Broken:
        def __init__(self, **k):
            pass

        def text(self, *a, **k):
            raise models.NoModel("429 RESOURCE_EXHAUSTED")

    monkeypatch.setattr(models, "Cascade", Broken)
    monkeypatch.setattr(local, "ask", lambda *a, **k: "Pariz.")
    said, problem = service.side_answer("koji je glavni grad Francuske", 0.5)
    assert said == local.UNSURE + "Pariz." and "nisam proverio" in said and problem == ""
    said, problem = service.side_answer("koji su moji planovi", 0.5)
    assert said == "" and "429" in problem


def test_a_slow_local_model_gets_the_time_a_failed_side_model_left(monkeypatch):
    monkeypatch.undo()
    from core import models

    class Broken:
        def __init__(self, **k):
            pass

        def text(self, *a, **k):
            raise models.NoModel("429 RESOURCE_EXHAUSTED")

    monkeypatch.setattr(models, "Cascade", Broken)
    monkeypatch.setattr(service, "LOCAL_EXTRA_S", 0.1)
    monkeypatch.setattr(local, "ask", lambda *a, **k: time.sleep(0.4) or "Pariz.")
    said, _ = service.side_answer("koji je glavni grad Francuske", 1.0)
    assert said == local.UNSURE + "Pariz."


@pytest.mark.parametrize("raw", ["<think>hm</think>", "DALJE", "Это ответ", "x" * 500, ""])
def test_unusable_local_answers_are_refused(raw):
    assert local.usable(raw) == ""


def voice(text, desk=None):
    desk = desk or Desk()
    turn = service.VoiceTurn(desk.basics)
    for part in text.split(" "):
        turn.heard(part + " ")
    return desk, turn


def test_a_tool_call_in_a_known_turn_gets_the_ready_answer():
    desk, turn = voice("proveri sistemske parametre")
    reply = turn.tool_reply()
    assert reply.startswith(service.GIVEN) and "Sistem je u redu, ser." in reply
    assert desk.shown == [("Sistem je u redu, ser.", service.LOCAL)]
    assert turn.tool_reply().startswith(service.GIVEN) and len(desk.shown) == 1


def test_what_the_model_makes_up_before_the_answer_is_not_heard():
    desk, turn = voice("koliko je sati")
    assert turn.sound(b"pogresno") is False and turn.said("Devet je sati") is False
    exact, held, words = turn.complete()
    assert exact == "Sada je 10:07, ser." and held == [] and words == []
    assert turn.sound(b"tacno") is True
    assert turn.complete() == ("", [], []) and len(desk.shown) == 1


def test_other_turns_are_untouched():
    desk, turn = voice("napiši esej o procesorima")
    assert turn.sound(b"a") is True and turn.said("Evo") is True and turn.tool_reply() is None
    assert turn.complete() == ("", [], []) and desk.shown == []


def test_held_sound_is_released_when_the_sentence_turns_out_to_be_another():
    desk, turn = voice("koliko je sati")
    assert turn.sound(b"prvi") is False
    turn.heard("leta do Tokija ")
    exact, held, _ = turn.complete()
    assert exact == "" and held == [b"prvi"] and desk.shown == []


def test_an_unspoken_hand_over_does_not_swallow_the_next_turn():
    desk, turn = voice("koliko je sati")
    turn.tool_reply()
    desk.now = service.HAND_S + 1
    turn.sound(b"x")
    assert not turn.turn.handed


def test_an_empty_turn_is_answered_only_when_something_was_asked():
    desk = Desk()
    desk.basics.empty_turn("hm")
    assert not service.expects_answer("da") and not service.expects_answer("lepo vreme danas napolju")
    desk.basics.empty_turn("koliko je sati")
    desk.settle()
    assert desk.shown == [("Sada je 10:07, ser.", service.LOCAL)]


def test_operate_hands_back_the_ready_answer(monkeypatch):
    from core import last_utterance
    from plugins import operate

    monkeypatch.setattr(last_utterance, "latest", lambda *a, **k: "proveri sistemske parametre")
    monkeypatch.setattr(operate.lifecycle, "spawn", lambda *a, **k: pytest.fail("the agent was started"))
    reply = operate.run({"task": "check the system parameters with Task Manager"})
    assert reply.startswith(service.GIVEN) and "Sistem je u redu" in reply


def test_reading_a_sentence_out_never_starts_a_tool():
    desk = Desk()
    turn = service.VoiceTurn(desk.basics)
    turn.spoken_for()
    assert turn.tool_reply() == service.READ_ONLY
    assert turn.sound(b"glas") is True and turn.said("Sada je 10:07") is False
    turn.complete()
    turn.heard("napiši esej ")
    assert turn.tool_reply() is None


def test_an_action_the_model_only_talked_about_is_really_done():
    desk, turn = voice("otvori Notepad")
    assert turn.tool_reply() is None
    turn.complete()
    assert desk.acted == []
    desk, turn = voice("otvori Notepad")
    assert turn.sound(b"Otvaram") is True
    turn.complete()
    desk.settle()
    assert desk.acted[0][0] == "open_app" and desk.said == []


def test_an_answer_cut_off_in_the_middle_is_asked_for_again_once():
    desk = Desk()
    desk.basics.handle("objasni ukratko šta je RAM")
    turn = service.VoiceTurn(desk.basics)
    assert turn.sound(b"RAM je") is True
    desk.now = 5.0
    desk.basics.reconnected()
    for _ in range(100):
        if len(desk.sent) == 2:
            break
        time.sleep(0.01)
    assert desk.sent[1] == service.AGAIN + "objasni ukratko šta je RAM"
    desk.basics.reconnected()
    time.sleep(0.05)
    assert len(desk.sent) == 2


def test_the_first_sound_is_not_yet_an_answer():
    desk = Desk()
    desk.basics.handle("objasni ukratko šta je RAM")
    desk.now = 8.0
    service.VoiceTurn(desk.basics).sound(b"RAM je")
    desk.now = 8.0 + service.LIVE_WAIT_S - 0.1
    assert desk.basics.overdue() == ""
    desk.now = 8.0 + service.LIVE_WAIT_S + 0.1
    assert desk.basics.overdue() == "objasni ukratko šta je RAM"


def test_a_finished_answer_is_not_asked_for_again():
    desk = Desk()
    desk.basics.handle("objasni ukratko šta je RAM")
    desk.basics.answered()
    desk.basics.reconnected()
    time.sleep(0.05)
    assert len(desk.sent) == 1

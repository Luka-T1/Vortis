import json
from datetime import date, datetime

import pytest

from core import hold, modes
from plugins import work_mode


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    from core import srs

    monkeypatch.setattr(srs, "PATH", tmp_path / "cards.json")
    hold.use_store(tmp_path / "held.json")
    yield
    hold.use_store(tmp_path / "held.json")


def at(hour, minute=0, day=20):
    return datetime(2026, 12, day, hour, minute).timestamp()


def test_no_mode_changes_nothing():
    assert modes.current() is None and modes.talks_first() and modes.block() == ""
    assert not any(modes.holds(k) for k in ("message", "todoist", "report"))


def test_enter_leave_logs_the_time_and_tells_listeners():
    calls = []
    modes.on_change(lambda: calls.append(1))
    modes.enter("study", now=at(10))
    assert not modes.talks_first() and modes.holds("message") and "studying" in modes.block()
    mode, minutes, items = modes.leave(at(11, 30))
    assert (mode.key, minutes, items) == ("study", 90, []) and len(calls) == 2
    assert modes.minutes_on(date(2026, 12, 20), at(20)) == {"study": 90}
    assert modes.leave() is None


def test_switching_closes_the_old_mode_and_again_keeps_the_start():
    modes.enter("study", now=at(10))
    modes.enter("study", 60, now=at(10, 30))
    assert modes.status(at(10, 40)) == {"mode": "study", "minutes": 40, "left": 50}
    modes.enter("work", now=at(11))
    assert modes.minutes_on(date(2026, 12, 20), at(11, 20)) == {"study": 60, "work": 20}


def test_mode_survives_a_restart(monkeypatch):
    modes.enter("work", now=at(10))
    monkeypatch.setattr(modes, "_state", None)
    assert modes.current().key == "work" and modes.status(at(10, 5))["minutes"] == 5


@pytest.mark.parametrize("text", ["", "[]", '{"mode": "x"}', '{"mode": "study", "since": null}'])
def test_broken_state_file_means_no_mode(text):
    modes.STATE.write_text(text, encoding="utf-8")
    assert modes.current() is None


def test_mode_ends_on_time_and_gives_what_was_held():
    modes.enter("study", 30, now=at(10))
    hold.add('"Nova poruka od Ane"')
    assert modes.step(at(10, 20)) is None
    text = modes.step(at(10, 31))
    assert "after 30 minutes" in text and "Ane" in text
    assert modes.current() is None and hold.pending() == []


def test_a_closed_pc_does_not_count_as_study_time():
    modes.enter("study", now=at(22))
    assert modes.step(at(22, 20)) is None
    assert "after 20 minutes" in modes.step(at(8, day=21))
    assert modes.minutes_on(date(2026, 12, 21), at(9, day=21)) == {}


def test_time_over_midnight_is_split_by_day():
    modes.enter("work", now=at(23, 30))
    modes.leave(at(0, 45, day=21))
    assert modes.minutes_on(date(2026, 12, 20), at(9, day=21)) == {"work": 30}
    assert modes.minutes_on(date(2026, 12, 21), at(9, day=21)) == {"work": 45}


def test_held_items_wait_for_away_and_for_the_next_quiet_mode():
    modes.enter("study")
    hold.add("poruka")
    assert modes.enter("work") == []
    hold.set_reason("away", True)
    assert modes.leave()[2] == [] and len(hold.pending()) == 1
    hold.set_reason("away", False)
    assert len(modes.enter("rest")) == 1


def test_plugin():
    assert "Which mode" in work_mode.run({"action": "on"})
    assert "for 45 minutes" in work_mode.run({"action": "on", "mode": "study", "minutes": 45})
    hold.add("poruka od Ane")
    assert "study mode is on" in work_mode.run({"action": "status"})
    assert "poruka od Ane" in work_mode.run({"action": "off"})
    assert work_mode.run({"action": "off"}) == "No mode was on."
    assert "could not be changed" in work_mode.run({"action": "on", "mode": "study", "minutes": "x"})


def _assistant():
    main = pytest.importorskip("main")
    app = main.JarvisLive.__new__(main.JarvisLive)
    app.said, app.cards = [], []
    app.deliver_say = app.said.append
    app._duet_card = lambda title, body: app.cards.append(title)
    app.ui = type("UI", (), {"write_log": lambda self, t: None})()
    return app


def test_messages_wait_but_event_reminders_do_not():
    app = _assistant()
    modes.enter("study")
    app._local_notice("Nova poruka od Ana na WhatsApp-u: tajni tekst", True)
    app._agenda_reminder("Ser, imate 3 Todoist zadataka", "TODOIST")
    assert app.said == [] and "tajni" not in json.dumps(hold.pending(), ensure_ascii=False)
    assert "Ana" in hold.pending()[0]["text"]
    app._agenda_reminder("Ser, za 15 minuta: ispit, u 12:00.", "PODSETNIK")
    assert len(app.said) == 1 and app.cards == ["TODOIST", "PODSETNIK"]
    modes.leave()
    app._local_notice("Nova poruka od Ana na WhatsApp-u: tekst", True)
    assert len(app.said) == 2


def test_hud_gets_the_mode_name():
    from core.hud_state import STATE

    modes.enter("rest")
    assert STATE._data["assistant_mode"] == "ODMOR"
    modes.leave()
    assert STATE._data["assistant_mode"] == ""

import json
from datetime import date, datetime, timezone

import pytest

from core import agenda
from core.routines import ownership
from core.routines.engine import RoutineEngine

main = pytest.importorskip("main")

ALL = [1, 2, 3, 4, 5, 6, 7]


@pytest.fixture
def defaults(tmp_path, monkeypatch):
    path = tmp_path / "defaults" / "routine_owners.json"
    monkeypatch.setattr(ownership, "OWNERS_PATH", path)
    return path


class Host:
    def __init__(self):
        self.ran = []
        self.lines = []

    def ready(self):
        return True

    def idle_seconds(self):
        return 9999

    def say(self, text):
        self.ran.append(("say", text))

    def prompt(self, text):
        self.ran.append(("prompt", text))

    def builtin(self, name, options):
        self.ran.append(("builtin", name))

    def log(self, text):
        self.lines.append(text)


class Clock:
    def __init__(self, dt):
        self.t = dt.timestamp()

    def __call__(self):
        return self.t

    def at(self, dt):
        self.t = dt.timestamp()


def engine(tmp_path, start):
    clock, host = Clock(start), Host()
    eng = RoutineEngine(tmp_path / "routines.json", host, clock=clock, autostart=False, log=lambda t: None)
    return eng, clock, host


def test_moved_routines_belong_to_duet_by_default(defaults):
    for key in ("morning_brief", "opening_briefing", "news_watch", "checkin", "hackathon_radar",
                "todoist_overdue"):
        assert ownership.owner(key) == ownership.DUET
        assert not ownership.vortis_runs(key)


def test_event_reminders_and_tests_stay_with_vortis(defaults):
    assert ownership.owner("event_reminders") == ownership.VORTIS
    assert ownership.owner("test_rotation") == ownership.VORTIS
    assert ownership.owner("duet_poll") == ownership.VORTIS


def test_every_routine_has_text_and_a_known_category(defaults):
    keys = [r.key for r in ownership.ROUTINES]
    assert len(keys) == len(set(keys))
    for r in ownership.ROUTINES:
        assert r.category in ownership.CATEGORY_TITLES
        assert r.owner in (ownership.DUET, ownership.VORTIS)
        assert r.name and r.schedule and r.description


def test_override_file_moves_a_routine_back(defaults):
    ownership.set_owner("news_watch", ownership.VORTIS)
    assert ownership.vortis_runs("news_watch")
    assert not ownership.vortis_runs("checkin")
    ownership.set_owner("news_watch", ownership.DUET)
    assert not ownership.vortis_runs("news_watch")


def test_only_moved_routines_can_change_owner(defaults):
    with pytest.raises(ValueError):
        ownership.set_owner("event_reminders", ownership.DUET)
    with pytest.raises(ValueError):
        ownership.set_owner("news_watch", "somebody")
    defaults.parent.mkdir(parents=True, exist_ok=True)
    defaults.write_text(json.dumps({"event_reminders": "duet"}), encoding="utf-8")
    assert ownership.owner("event_reminders") == ownership.VORTIS


def test_broken_override_file_means_defaults(defaults):
    defaults.parent.mkdir(parents=True, exist_ok=True)
    defaults.write_text("{not json", encoding="utf-8")
    assert ownership.owner("morning_brief") == ownership.DUET
    defaults.write_text("[1]", encoding="utf-8")
    assert ownership.owner("morning_brief") == ownership.DUET


def test_builtin_names_map_to_table_keys(defaults):
    assert ownership.key_for_builtin("briefing") == "opening_briefing"
    assert ownership.key_for_builtin("hackathon_radar") == "hackathon_radar"
    assert ownership.key_for_builtin("duet_scan") == "duet_scan"
    assert ownership.key_for_builtin("something_else") is None
    assert ownership.builtin_runs_here("something_else")
    assert ownership.builtin_runs_here("duet_scan")
    assert not ownership.builtin_runs_here("morning_brief")


def test_table_text_lists_who_does_what(defaults):
    text = ownership.table_text()
    assert "Jutarnji pregled (Duet)" in text
    assert "Podsetnici za događaje (Vortis)" in text
    assert "Dnevni testovi (Vortis)" in text


def test_timed_builtin_owned_by_duet_does_not_fire(tmp_path, defaults):
    eng, clock, host = engine(tmp_path, datetime(2026, 12, 8, 22, 0))
    r = eng.add(name="Morning brief", kind="builtin", builtin="morning_brief", system=True,
                trigger={"type": "time", "rule": {"type": "weekly", "time": "08:00", "days": ALL}})
    clock.at(datetime(2026, 12, 9, 8, 1))
    eng.tick()
    assert host.ran == []
    after = eng.get(r["id"])
    assert after["runs"] == 0 and after["last_result"] == "skipped: owned by Duet"
    assert datetime.fromtimestamp(after["next_ts"]) == datetime(2026, 12, 10, 8, 0)


def test_startup_and_idle_builtins_owned_by_duet_do_not_fire(tmp_path, defaults):
    eng, clock, host = engine(tmp_path, datetime(2026, 12, 9, 9, 0))
    eng.add(name="Opening briefing", kind="builtin", builtin="briefing", system=True,
            trigger={"type": "startup"})
    eng.add(name="Check-in", kind="builtin", builtin="checkin", system=True,
            trigger={"type": "idle", "minutes": 15, "cooldown": 20})
    eng.session_started(True)
    eng.tick()
    assert host.ran == []


def test_the_removed_radar_is_skipped_not_failed(tmp_path, defaults):
    eng, clock, host = engine(tmp_path, datetime(2026, 12, 8, 22, 0))
    r = eng.add(name="Hackathon radar", kind="builtin", builtin="hackathon_radar", system=True,
                trigger={"type": "time", "rule": {"type": "weekly", "time": "07:00", "days": ALL}})
    clock.at(datetime(2026, 12, 9, 7, 5))
    eng.tick()
    assert eng.get(r["id"])["last_result"] == "skipped: owned by Duet"


def test_running_it_on_demand_still_works(tmp_path, defaults):
    eng, clock, host = engine(tmp_path, datetime(2026, 12, 9, 9, 0))
    r = eng.add(name="News watch", kind="builtin", builtin="news_watch", system=True,
                trigger={"type": "time", "rule": {"type": "interval", "minutes": 30,
                                                  "start": "00:00", "end": "23:59"}})
    assert eng.run_now(r["id"]) == "ran"
    assert host.ran == [("builtin", "news_watch")]


def test_owner_back_to_vortis_fires_again(tmp_path, defaults):
    ownership.set_owner("morning_brief", ownership.VORTIS)
    eng, clock, host = engine(tmp_path, datetime(2026, 12, 8, 22, 0))
    eng.add(name="Morning brief", kind="builtin", builtin="morning_brief", system=True,
            trigger={"type": "time", "rule": {"type": "weekly", "time": "08:00", "days": ALL}})
    clock.at(datetime(2026, 12, 9, 8, 1))
    eng.tick()
    assert host.ran == [("builtin", "morning_brief")]


def test_routines_the_user_set_up_are_not_touched(tmp_path, defaults):
    eng, clock, host = engine(tmp_path, datetime(2026, 12, 8, 22, 0))
    eng.add(name="Water", kind="say", text="Drink water",
            trigger={"type": "time", "rule": {"type": "weekly", "time": "09:00", "days": ALL}})
    eng.add(name="Build", kind="prompt", text="Check the build",
            trigger={"type": "time", "rule": {"type": "weekly", "time": "09:00", "days": ALL}})
    clock.at(datetime(2026, 12, 9, 9, 1))
    eng.tick()
    assert sorted(k for k, _ in host.ran) == ["prompt", "say"]


def test_technical_builtins_keep_running(tmp_path, defaults):
    eng, clock, host = engine(tmp_path, datetime(2026, 12, 8, 22, 0))
    eng.add(name="Duet scan", kind="builtin", builtin="duet_scan", system=True, quiet=True,
            trigger={"type": "time", "rule": {"type": "weekly", "time": "20:30", "days": ALL}})
    clock.at(datetime(2026, 12, 9, 20, 31))
    eng.tick()
    assert host.ran == [("builtin", "duet_scan")]


TZ = timezone.utc
DAY = date(2026, 12, 14)
META = {"date": "2026-12-14",
        "events": [{"title": "Predavanje", "start": "2026-12-14T09:00:00+00:00",
                    "end": "2026-12-14T10:30:00+00:00"}],
        "todoist_due": [{"title": "Predaj izveštaj", "due": "2026-12-13", "overdue": True}]}


def test_todoist_overdue_reminder_is_off_but_event_reminders_stay(tmp_path, monkeypatch, defaults):
    monkeypatch.setattr(agenda, "PATH", tmp_path / "agenda.json")
    said = []
    agenda.bind(lambda text, title: said.append((text, title)))
    try:
        agenda.store(META, DAY)
        assert agenda.tick(datetime(2026, 12, 14, 9, 30, tzinfo=TZ)) == 0
        assert agenda.tick(datetime(2026, 12, 14, 15, 0, tzinfo=TZ)) == 0
        assert agenda.tick(datetime(2026, 12, 14, 8, 0, tzinfo=TZ)) == 1
        assert said[0][1] == "PODSETNIK" and "za sat vremena" in said[0][0]
        assert agenda.tick(datetime(2026, 12, 14, 8, 46, tzinfo=TZ)) == 1
        assert "za 15 minuta" in said[1][0]
    finally:
        agenda.bind(None)


def test_todoist_reminder_returns_when_owner_is_vortis(tmp_path, monkeypatch, defaults):
    ownership.set_owner("todoist_overdue", ownership.VORTIS)
    monkeypatch.setattr(agenda, "PATH", tmp_path / "agenda.json")
    said = []
    agenda.bind(lambda text, title: said.append((text, title)))
    try:
        agenda.store(META, DAY)
        assert agenda.tick(datetime(2026, 12, 14, 9, 30, tzinfo=TZ)) == 1
        assert said[0][1] == "TODOIST"
    finally:
        agenda.bind(None)


def test_opening_brief_at_start_is_skipped_when_duet_owns_it(tmp_path, monkeypatch, defaults):
    from plugins import morning_brief

    monkeypatch.setattr(morning_brief, "BRIEFS", tmp_path)
    morning_brief.today_path().write_text("Good morning.\n---\n# Schedule\n- nothing", encoding="utf-8")
    monkeypatch.setattr(main.inputlock, "held", lambda: False)
    app = main.JarvisLive.__new__(main.JarvisLive)
    shown, said = [], []
    app.ui = type("UI", (), {"show_content": lambda self, t, x: shown.append(t),
                             "write_log": lambda self, x: None})()
    app._routines = None
    app.plugin_say = said.append
    app._open_with_brief()
    assert shown == [] and said == []
    ownership.set_owner("morning_brief", ownership.VORTIS)
    app._open_with_brief()
    assert shown == ["Morning brief"] and said


def test_routine_list_says_which_ones_belong_to_duet(tmp_path, defaults):
    from actions.routines import _row

    eng, clock, host = engine(tmp_path, datetime(2026, 12, 9, 9, 0))
    news = eng.add(name="News watch", kind="builtin", builtin="news_watch", system=True,
                   trigger={"type": "idle", "minutes": 15, "cooldown": 20})
    scan = eng.add(name="Duet scan", kind="builtin", builtin="duet_scan", system=True,
                   trigger={"type": "idle", "minutes": 15, "cooldown": 20})
    assert "[owned by Duet, not run here]" in _row(eng, news)
    assert "[on]" in _row(eng, scan)

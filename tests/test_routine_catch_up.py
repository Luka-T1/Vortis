"""The morning briefing must still run when its time was missed.

Seen on the owner's machine: "Opening briefing" (built-in "briefing", weekly
07:00, all days) was skipped every day with "missed by N min", because the app
was not running or not ready between 07:00 and 07:45 (the built-in grace).
The engine then moved it to the next day, so it never ran at all.
"""
from datetime import datetime

from core.routines.engine import RoutineEngine


class Host:
    def __init__(self):
        self.ok = True
        self.ran = []
        self.lines = []

    def ready(self):
        return self.ok

    def idle_seconds(self):
        return 999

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


ALL = [1, 2, 3, 4, 5, 6, 7]


def engine(tmp_path, start):
    clock, host, logs = Clock(start), Host(), []
    eng = RoutineEngine(tmp_path / "routines.json", host, clock=clock, autostart=False, log=logs.append)
    return eng, clock, host, logs


def briefing(eng, builtin="briefing", **extra):
    return eng.add(name="Opening briefing", kind="builtin", builtin=builtin,
                   trigger={"type": "time", "rule": {"type": "weekly", "time": "07:00", "days": ALL}},
                   **extra)


def test_briefing_missed_at_seven_runs_when_the_app_starts_later(tmp_path):
    eng, clock, host, logs = engine(tmp_path, datetime(2026, 12, 8, 22, 0))
    r = briefing(eng)
    assert datetime.fromtimestamp(r["next_ts"]) == datetime(2026, 12, 9, 7, 0)
    clock.at(datetime(2026, 12, 9, 13, 38))          # the app comes up hours later
    eng.tick()
    assert host.ran == [("builtin", "briefing")]
    after = eng.get(r["id"])
    assert datetime.fromtimestamp(after["next_ts"]) == datetime(2026, 12, 10, 7, 0)
    assert not any("skipped" in m for m in logs)
    eng.tick()
    assert host.ran == [("builtin", "briefing")]      # once a day, not again


def test_briefing_waits_for_the_assistant_the_same_day(tmp_path):
    eng, clock, host, logs = engine(tmp_path, datetime(2026, 12, 8, 22, 0))
    r = briefing(eng)
    host.ok = False                                    # locked screen, or not connected yet
    clock.at(datetime(2026, 12, 9, 9, 0))
    eng.tick()
    assert host.ran == []
    assert datetime.fromtimestamp(eng.get(r["id"])["next_ts"]) == datetime(2026, 12, 9, 7, 0)
    host.ok = True
    clock.at(datetime(2026, 12, 9, 9, 20))
    eng.tick()
    assert host.ran == [("builtin", "briefing")]


def test_after_days_off_only_today_is_caught_up(tmp_path):
    eng, clock, host, logs = engine(tmp_path, datetime(2026, 12, 2, 22, 0))
    r = briefing(eng, builtin="morning_brief")
    clock.at(datetime(2026, 12, 9, 8, 30))            # the app was off for a week
    eng.tick()
    assert host.ran == [("builtin", "morning_brief")]
    assert datetime.fromtimestamp(eng.get(r["id"])["next_ts"]) == datetime(2026, 12, 10, 7, 0)


def test_yesterdays_missed_run_is_not_caught_up_after_midnight(tmp_path):
    eng, clock, host, logs = engine(tmp_path, datetime(2026, 12, 8, 6, 0))
    r = briefing(eng)
    host.ok = False
    clock.at(datetime(2026, 12, 8, 23, 50))
    eng.tick()
    assert host.ran == []
    host.ok = True
    clock.at(datetime(2026, 12, 9, 0, 10))             # a new day, before today's 07:00
    eng.tick()
    assert host.ran == []
    assert datetime.fromtimestamp(eng.get(r["id"])["next_ts"]) == datetime(2026, 12, 9, 7, 0)


def test_other_routines_still_skip_when_missed(tmp_path):
    eng, clock, host, logs = engine(tmp_path, datetime(2026, 12, 8, 22, 0))
    eng.add(name="Stretch", kind="prompt", text="Remind me to stretch.",
            trigger={"type": "time", "rule": {"type": "weekly", "time": "07:00", "days": ALL}})
    clock.at(datetime(2026, 12, 9, 13, 38))
    eng.tick()
    assert host.ran == []
    assert any("missed by" in m for m in logs)


def test_catch_up_can_be_turned_off_per_routine(tmp_path):
    eng, clock, host, logs = engine(tmp_path, datetime(2026, 12, 8, 22, 0))
    r = briefing(eng)
    eng.update(r["id"], catch_up=False)
    clock.at(datetime(2026, 12, 9, 13, 38))
    eng.tick()
    assert host.ran == []


def test_startup_briefing_waits_past_the_window_while_locked(tmp_path):
    eng, clock, host, logs = engine(tmp_path, datetime(2026, 12, 9, 13, 0))
    mono = {"t": 0.0}
    eng._mono = lambda: mono["t"]
    eng.add(name="Opening briefing", kind="builtin", builtin="briefing", trigger={"type": "startup"})
    host.ok = False
    eng.session_started(True)
    mono["t"] = 600.0                                   # ten minutes behind the face lock
    eng.tick()
    assert host.ran == []
    host.ok = True
    eng.tick()
    assert host.ran == [("builtin", "briefing")]

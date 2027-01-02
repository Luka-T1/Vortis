import json
import time
from datetime import datetime, timedelta

import pytest

from core import hold
from core.routines import desktop
from core.routines import rules as R
from core.routines.engine import RoutineEngine


class Host:
    def __init__(self):
        self.ok, self.ran = True, []

    def ready(self):
        return self.ok

    def idle_seconds(self):
        return 999

    def say(self, text):
        self.ran.append(text)

    prompt = say


@pytest.fixture(autouse=True)
def _nothing_held(monkeypatch):
    monkeypatch.setattr(hold, "active", lambda: False)


@pytest.fixture
def summer_time(monkeypatch):
    if hasattr(time, "tzset"):
        monkeypatch.setenv("TZ", "Europe/Belgrade")
        time.tzset()
    if datetime(2027, 3, 28, 1).astimezone().utcoffset() == datetime(2027, 3, 28, 12).astimezone().utcoffset():
        pytest.skip("this machine's clock does not change on 28 March 2027")
    yield
    if hasattr(time, "tzset"):
        monkeypatch.undo()
        time.tzset()


def engine(tmp_path, start):
    clock, host = {"t": start.timestamp()}, Host()
    eng = RoutineEngine(tmp_path / "routines.json", host, clock=lambda: clock["t"], autostart=False, log=lambda t: None)
    return eng, clock, host


def at(clock, when):
    clock["t"] = when.timestamp()


def once(when):
    return {"type": "time", "rule": {"type": "once", "at_ts": when.timestamp()}}


def fired(tmp_path, rule, start, days):
    eng, clock, host = engine(tmp_path, start)
    eng.add(name="Pill", kind="say", text="Pill", trigger={"type": "time", "rule": rule})
    times, end = [], (start + timedelta(days=days)).timestamp()
    while clock["t"] < end:
        eng.tick()
        if len(host.ran) > len(times):
            times.append(datetime.fromtimestamp(clock["t"]).strftime("%d %H:%M"))
        clock["t"] += 300
    return times


@pytest.mark.parametrize("start, days", [
    (datetime(2027, 3, 26, 12), ["27", "28", "29"]),
    (datetime(2027, 10, 29, 12), ["30", "31", "01"]),
])
def test_daily_routine_keeps_its_hour_when_the_clock_changes(tmp_path, summer_time, start, days):
    assert fired(tmp_path, {"type": "weekly", "time": "08:00"}, start, 3) == [f"{d} 08:00" for d in days]


def test_monthly_routine_keeps_its_hour_when_the_clock_changes(summer_time):
    after = datetime.fromtimestamp(datetime(2027, 3, 1, 12).timestamp(), R.LOCAL)
    found = R.next_fire({"type": "monthly", "day": 31, "time": "09:00"}, after)
    assert found.timestamp() == datetime(2027, 3, 31, 9).timestamp()


def test_hour_that_happens_twice_fires_once(tmp_path, summer_time):
    assert fired(tmp_path, {"type": "weekly", "time": "02:30"}, datetime(2027, 10, 30, 12), 2) == ["31 02:30", "01 02:30"]


def test_interval_goes_on_through_the_repeated_hour(tmp_path, summer_time):
    got = fired(tmp_path, {"type": "interval", "minutes": 60}, datetime(2027, 10, 31, 0, 30), 0.2)
    assert got == ["31 01:00", "31 02:00", "31 02:00", "31 03:00", "31 04:00", "31 05:00"]


def test_one_off_for_summer_set_in_winter_keeps_its_hour(monkeypatch, summer_time):
    from actions import routines as tool

    rule = tool._trigger({"at": "2027-07-15 09:00"})["rule"]
    assert datetime.fromtimestamp(rule["at_ts"]) == datetime(2027, 7, 15, 9)


def test_refused_update_leaves_the_reminder_alone(tmp_path):
    eng, clock, host = engine(tmp_path, datetime(2027, 1, 2, 12))
    r = eng.add(name="Dentist", kind="say", text="Dentist", trigger=once(datetime(2027, 1, 3, 9)))
    with pytest.raises(ValueError):
        eng.update(r["id"], name="Moved", trigger=once(datetime(2027, 1, 2, 9)))
    assert eng.get(r["id"]) == r
    eng.tick()
    at(clock, datetime(2027, 1, 3, 9))
    eng.tick()
    assert host.ran == ["Dentist"]


@pytest.mark.parametrize("kind", ["say", "prompt"])
def test_missed_one_off_is_told_late_and_only_once(tmp_path, kind):
    eng, clock, host = engine(tmp_path, datetime(2027, 1, 2, 12))
    eng.add(name="Clinic", kind=kind, text="Call the clinic", trigger=once(datetime(2027, 1, 2, 14)))
    host.ok = False
    at(clock, datetime(2027, 1, 2, 16, 5))
    eng.tick()
    assert host.ran == [] and len(eng.list()) == 1
    host.ok = True
    at(clock, datetime(2027, 1, 3, 8))
    eng.tick()
    eng.tick()
    assert len(host.ran) == 1 and "Call the clinic" in host.ran[0] and "14:00" in host.ran[0]
    assert eng.list() == []


def test_one_off_on_time_has_no_late_note(tmp_path):
    eng, clock, host = engine(tmp_path, datetime(2027, 1, 2, 12))
    eng.add(name="Clinic", kind="say", text="Call the clinic", trigger=once(datetime(2027, 1, 2, 14)))
    at(clock, datetime(2027, 1, 2, 14, 1))
    eng.tick()
    assert host.ran == ["Call the clinic"]


def test_one_off_waits_out_the_quiet_hours(tmp_path):
    eng, clock, host = engine(tmp_path, datetime(2027, 1, 2, 12))
    eng.set_quiet_hours("22:00-07:00")
    eng.add(name="Clinic", kind="say", text="Call the clinic", quiet=True, trigger=once(datetime(2027, 1, 2, 23)))
    at(clock, datetime(2027, 1, 2, 23, 1))
    eng.tick()
    assert host.ran == []
    at(clock, datetime(2027, 1, 3, 7, 1))
    eng.tick()
    assert len(host.ran) == 1


def test_damaged_routines_file_is_set_aside(tmp_path):
    path = tmp_path / "routines.json"
    damaged = '{"version": 1, "seeded": true, "routines": [{"id": "r1", "na'
    path.write_text(damaged, encoding="utf-8")
    eng, _, _ = engine(tmp_path, datetime(2027, 1, 2, 12))
    desktop.seed_defaults(eng, True)
    kept = list(tmp_path.glob("routines.json.broken-*"))
    assert [p.read_text(encoding="utf-8") for p in kept] == [damaged]
    assert json.loads(path.read_text(encoding="utf-8"))["seeded"]


def test_unreadable_routines_file_is_never_replaced(tmp_path, monkeypatch):
    path = tmp_path / "routines.json"
    path.write_text('{"version": 1, "routines": []}', encoding="utf-8")
    before = path.read_bytes()
    real = type(path).read_text

    def locked(self, *a, **k):
        if self.name == "routines.json":
            raise PermissionError("in use")
        return real(self, *a, **k)

    monkeypatch.setattr(type(path), "read_text", locked)
    with pytest.raises(OSError):
        eng, _, _ = engine(tmp_path, datetime(2027, 1, 2, 12))
        desktop.seed_defaults(eng, True)
    assert path.read_bytes() == before and [p.name for p in tmp_path.glob("routines*")] == ["routines.json"]

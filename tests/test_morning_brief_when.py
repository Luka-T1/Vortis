from datetime import date, datetime, timedelta, timezone

import pytest

from plugins import morning_brief as mb

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 14, 21, 30, tzinfo=TZ)


def test_sutra_0700_is_tomorrow_at_seven():
    day, target = mb.resolve_when("sutra 07:00", NOW)
    assert day == date(2026, 12, 15)
    assert target == datetime(2026, 12, 15, 7, 0, tzinfo=TZ)


@pytest.mark.parametrize("text", ["sutra u 7:00", "tomorrow 7:00", "Sutra 07h", "sutra 7.00"])
def test_variants_of_tomorrow_seven(text):
    assert mb.resolve_when(text, NOW)[1] == datetime(2026, 12, 15, 7, 0, tzinfo=TZ)


def test_time_already_passed_today_means_tomorrow():
    assert mb.resolve_when("07:00", NOW)[1] == datetime(2026, 12, 15, 7, 0, tzinfo=TZ)
    assert mb.resolve_when("23:00", NOW)[1] == datetime(2026, 12, 14, 23, 0, tzinfo=TZ)


def test_empty_means_now_today():
    assert mb.resolve_when("", NOW) == (date(2026, 12, 14), None)


def test_day_without_time():
    assert mb.resolve_when("sutra", NOW) == (date(2026, 12, 15), None)
    assert mb.resolve_when("2026-12-20", NOW)[0] == date(2026, 12, 20)


def test_prompt_uses_requested_day(monkeypatch):
    monkeypatch.setattr(mb, "PRIORITIES", mb.Path("nonexistent-priorities.md"))
    monkeypatch.setattr(mb, "_extras", lambda: "")
    monkeypatch.setattr(mb.profile, "load", lambda: "")
    monkeypatch.setattr(mb, "_sections", lambda day=None: "")
    text = mb._prompt("English", False, date(2026, 12, 15))
    assert "15 December 2026" in text and "events of" in text


def test_run_schedules_instead_of_running_now(monkeypatch):
    calls = []
    started = []
    monkeypatch.setattr(mb, "schedule", lambda target, lang, drafts, player: calls.append(target) or "routine")
    monkeypatch.setattr(mb, "start", lambda *a, **k: started.append(a))
    target = datetime.now().astimezone().replace(hour=7, minute=0, second=0, microsecond=0) + timedelta(days=1)
    out = mb.run({"when": "sutra 07:00"})
    assert calls == [target] and started == []
    assert "not now" in out and target.date().isoformat() in out


def test_schedule_registers_once_routine_for_that_moment():
    class Engine:
        def __init__(self):
            self.rows = []

        def add(self, **kw):
            self.rows.append(kw)

    eng = Engine()
    from core.routines import desktop

    target = datetime(2026, 12, 15, 7, 0, tzinfo=TZ)
    import plugins.morning_brief as module

    original = desktop.engine
    desktop.engine = lambda: eng
    try:
        assert module.schedule(target, "Serbian", True, None) == "routine"
    finally:
        desktop.engine = original
    row = eng.rows[0]
    assert row["trigger"]["rule"] == {"type": "once", "at_ts": target.timestamp()}
    assert "2026-12-15" in row["text"] and row["kind"] == "prompt"

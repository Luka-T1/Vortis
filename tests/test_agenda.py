from datetime import date, datetime, timedelta, timezone

import pytest

from core import agenda, duet_bridge as duet

TZ = timezone.utc
DAY = date(2026, 12, 14)


def at(h, m=0):
    return datetime(2026, 12, 14, h, m, tzinfo=TZ)


EVENTS_ONLY = {"date": "2026-12-14", "todoist_due": [], "events": [
    {"title": "Predavanje", "start": "2026-12-14T09:00:00+00:00", "end": "2026-12-14T10:30:00+00:00"}]}
META = {"type": "agenda", "date": "2026-12-14",
        "events": [{"title": "Sastanak sa mentorom", "start": "2026-12-14T11:00:00+00:00", "end": "2026-12-14T12:00:00+00:00"},
                   {"title": "Predavanje", "start": "2026-12-14T09:00:00+00:00", "end": "2026-12-14T10:30:00+00:00"}],
        "todoist_due": [{"title": "Predaj izveštaj", "due": "2026-12-13", "overdue": True},
                        {"title": "Kupi baterije", "due": "2026-12-14", "overdue": False}]}


class FrozenDate(date):
    @classmethod
    def today(cls):
        return DAY


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(agenda, "PATH", tmp_path / "agenda.json")
    monkeypatch.setattr(agenda, "date", FrozenDate)
    said = []
    agenda.bind(lambda text, title: said.append((text, title)))
    yield said
    agenda.bind(None)


def test_parse_sorts_and_normalises():
    entry = agenda.parse(META)
    assert [e["title"] for e in entry["events"]] == ["Predavanje", "Sastanak sa mentorom"]
    assert entry["todoist_due"][0]["overdue"] is True


def test_parse_accepts_yaml_native_types():
    entry = agenda.parse({"date": DAY, "events": [{"title": "X", "start": datetime(2026, 12, 14, 9, 0)}]})
    assert entry["date"] == "2026-12-14" and entry["events"][0]["start"].startswith("2026-12-14T09:00")


def test_parse_rejects_bad_date_and_lists():
    with pytest.raises(ValueError):
        agenda.parse({"date": "danas", "events": []})
    with pytest.raises(ValueError):
        agenda.parse({"date": "2026-12-14", "events": "x"})


def test_parse_skips_malformed_rows():
    entry = agenda.parse({"date": "2026-12-14", "events": [{"title": "", "start": "2026-12-14T09:00:00"},
                                                           {"title": "A"}, "x"], "todoist_due": [{"due": "x"}]})
    assert entry["events"] == [] and entry["todoist_due"] == []


def test_store_keeps_latest_per_date_and_prunes():
    agenda.store(META, DAY)
    agenda.store({**META, "events": []}, DAY)
    assert agenda.load(DAY)["events"] == []
    agenda.store({"date": "2026-12-01", "events": []}, DAY)
    assert agenda.load("2026-12-01") is None


def test_reminders_at_60_and_15_minutes(store):
    agenda.store(EVENTS_ONLY, DAY)
    assert agenda.tick(at(8, 0)) == 1
    assert "za sat vremena" in store[0][0] and "Predavanje" in store[0][0] and "09:00" in store[0][0]
    assert agenda.tick(at(8, 2)) == 0
    assert agenda.tick(at(8, 45)) == 1
    assert "za 15 minuta" in store[1][0]
    assert agenda.tick(at(8, 46)) == 0


def test_no_late_reminders(store):
    agenda.store(EVENTS_ONLY, DAY)
    assert agenda.tick(at(8, 6)) == 0
    assert agenda.tick(at(8, 51)) == 0
    assert agenda.tick(at(9, 0)) == 0
    assert store == []


def test_fired_survive_restart_and_agenda_refresh(store):
    agenda.store(EVENTS_ONLY, DAY)
    agenda.tick(at(8, 0))
    agenda.store(EVENTS_ONLY, DAY)
    assert agenda.tick(at(8, 1)) == 0
    assert len(store) == 1


def test_nothing_without_agenda_for_today(store):
    agenda.store({**META, "date": "2026-12-13"}, DAY)
    assert agenda.tick(at(8, 0)) == 0
    assert agenda.tick(at(10, 0)) == 0
    assert store == []


def test_todoist_once_before_noon_and_once_afternoon(store):
    agenda.store({**META, "events": []}, DAY)
    assert agenda.tick(at(7, 0)) == 0
    assert agenda.tick(at(9, 30)) == 1
    assert "1 kasni" in store[0][0] and "Predaj izveštaj" in store[0][0]
    assert agenda.tick(at(10, 30)) == 0
    assert agenda.tick(at(13, 0)) == 0
    assert agenda.tick(at(15, 0)) == 1
    assert agenda.tick(at(16, 0)) == 0
    assert agenda.tick(at(19, 0)) == 0


def test_no_todoist_reminder_when_nothing_due(store):
    agenda.store({**META, "events": [], "todoist_due": []}, DAY)
    assert agenda.tick(at(9, 30)) == 0


def test_bridge_stores_agenda_and_sends_one_short_card(tmp_path, monkeypatch):
    base = tmp_path / "duet"
    for sub in (duet.INBOX, duet.OUTBOX, duet.DONE):
        (base / sub).mkdir(parents=True)
    monkeypatch.setenv("DUET_DIR", str(base))
    monkeypatch.setattr("core.duet_home.ENV_FILES", ())
    monkeypatch.setattr(duet, "HOME", tmp_path / "home")
    monkeypatch.setattr(duet, "LEDGER", tmp_path / "home" / "duet_ledger.json")
    monkeypatch.setattr(duet, "_pending_log", duet.deque(maxlen=50))
    path = base / duet.INBOX / "agenda.md"
    meta = {k: v for k, v in META.items() if k != "type"}
    import yaml

    path.write_text("---\n" + yaml.safe_dump({"type": "agenda", **meta}, allow_unicode=True) + "---\n\nplan\n",
                    encoding="utf-8")
    calls = []
    done = base / duet.DONE
    assert duet.process_file(path, done, lambda p, t, i: calls.append((p, t, i)))
    assert len(calls) == 1 and calls[0][2]["type"] == "agenda" and calls[0][0] == "low"
    assert "Događaja: 2" in calls[0][2]["body"] and len(calls[0][2]["body"]) < 160
    assert agenda.load("2026-12-14")["events"][0]["title"] == "Predavanje"
    assert duet.recent_results() == []


def test_bridge_skips_invalid_agenda(tmp_path, monkeypatch):
    base = tmp_path / "duet"
    for sub in (duet.INBOX, duet.DONE):
        (base / sub).mkdir(parents=True)
    monkeypatch.setenv("DUET_DIR", str(base))
    monkeypatch.setattr("core.duet_home.ENV_FILES", ())
    monkeypatch.setattr(duet, "HOME", tmp_path / "home")
    monkeypatch.setattr(duet, "_pending_log", duet.deque(maxlen=50))
    path = base / duet.INBOX / "bad.md"
    path.write_text("---\ntype: agenda\ndate: nesto\n---\n\nx\n", encoding="utf-8")
    assert duet.process_file(path, base / duet.DONE) is False
    assert path.exists()


def tomorrow_at(h, m=0):
    return datetime(2026, 12, 15, h, m, tzinfo=TZ)


MORNING = {"date": "2026-12-15", "todoist_due": [], "events": [
    {"title": "Rano predavanje", "start": "2026-12-15T07:30:00+00:00", "end": "2026-12-15T09:00:00+00:00"}]}


def test_tomorrow_morning_event_remindes_across_midnight(store):
    agenda.store(MORNING, DAY)
    assert agenda.tick(at(23, 50)) == 0
    assert agenda.tick(tomorrow_at(6, 30)) == 1
    assert "za sat vremena" in store[0][0] and "Rano predavanje" in store[0][0] and "07:30" in store[0][0]
    assert agenda.tick(tomorrow_at(7, 15)) == 1
    assert "za 15 minuta" in store[1][0]


def test_event_just_after_midnight_reminds_the_evening_before(store):
    early = {"date": "2026-12-15", "todoist_due": [], "events": [
        {"title": "Noćna smena", "start": "2026-12-15T00:30:00+00:00", "end": ""}]}
    agenda.store(early, DAY)
    assert agenda.tick(at(23, 30)) == 1
    assert "Noćna smena" in store[0][0]
    assert agenda.tick(tomorrow_at(0, 15)) == 1
    assert agenda.tick(at(23, 31)) == 0


def test_tomorrow_event_in_todays_entry_still_fires(store):
    agenda.store({"date": "2026-12-14", "todoist_due": [], "events": [
        {"title": "Rano", "start": "2026-12-15T00:20:00+00:00", "end": ""}]}, DAY)
    assert agenda.tick(at(23, 20)) == 1


def test_same_event_in_two_entries_fires_once(store):
    agenda.store(MORNING, DAY)
    agenda.store({"date": "2026-12-14", "todoist_due": [], "events": MORNING["events"]}, DAY)
    assert agenda.tick(tomorrow_at(6, 31)) == 1
    assert agenda.tick(tomorrow_at(6, 32)) == 0


def test_tomorrow_entry_has_no_todoist_reminder_today(store):
    agenda.store({**MORNING, "todoist_due": [{"title": "Zadatak", "due": "2026-12-15", "overdue": False}]}, DAY)
    assert agenda.tick(at(9, 0)) == 0
    assert store == []


BODY = """```yaml
events:
  - {title: "Ispit", start: "2026-12-14T09:00:00+00:00", end: "2026-12-14T11:00:00+00:00"}
todoist_due:
  - {title: "Doručak", due: "2026-12-14T06:45:00+01:00", overdue: false}
```
"""


def test_agenda_items_in_body_fence_are_stored():
    info = duet.handle_agenda({"type": "agenda", "date": "2026-12-14"}, BODY)
    entry = agenda.load("2026-12-14")
    assert [e["title"] for e in entry["events"]] == ["Ispit"]
    assert entry["todoist_due"][0]["title"] == "Doručak"
    assert "Ispit" in info["body"]


def test_front_matter_items_win_over_body():
    merged = duet.agenda_meta(dict(META), BODY)
    assert len(merged["events"]) == 2


def test_unreadable_body_keeps_meta():
    merged = duet.agenda_meta({"date": "2026-12-14"}, "```yaml\n: : [\n```")
    assert merged == {"date": "2026-12-14"}


KOLOKVIJUMI = [
    {"title": "Kolokvijum: Prevodioci", "start": "2026-12-17T19:15:00+01:00", "end": "2026-12-17T21:15:00+01:00"},
    {"title": "Kolokvijum: Baze podataka", "start": "2026-12-18T07:00:00+01:00", "end": "2026-12-18T09:00:00+01:00"},
]


def clock(day, h, m=0):
    return datetime(2026, 12, day, h, m, tzinfo=timezone(timedelta(hours=1)))


def test_add_events_groups_days_and_fires_60_and_15(store):
    agenda.add_events(KOLOKVIJUMI, today=date(2026, 12, 15))
    assert agenda.load("2026-12-17")["events"][0]["title"] == "Kolokvijum: Prevodioci"
    assert agenda.load("2026-12-18")["events"][0]["start"].startswith("2026-12-18T07:00")
    assert agenda.tick(clock(17, 18, 14)) == 0
    assert agenda.tick(clock(17, 18, 15)) == 1
    assert agenda.tick(clock(17, 18, 16)) == 0
    assert agenda.tick(clock(17, 19, 0)) == 1
    assert agenda.tick(clock(17, 19, 1)) == 0
    assert "za sat vremena" in store[0][0] and "za 15 minuta" in store[1][0]


def test_early_event_reminds_on_its_own_morning(store):
    agenda.add_events(KOLOKVIJUMI, today=date(2026, 12, 15))
    assert agenda.tick(clock(18, 6, 0)) == 1
    assert agenda.tick(clock(18, 6, 45)) == 1
    assert "Baze podataka" in store[0][0]


def test_calendar_events_survive_duet_refresh_without_duplicates(store):
    agenda.add_events(KOLOKVIJUMI, today=date(2026, 12, 15))
    agenda.store({"date": "2026-12-17", "events": [], "todoist_due": []}, date(2026, 12, 15))
    assert len(agenda.load("2026-12-17")["events"]) == 1
    agenda.store({"date": "2026-12-17", "events": [KOLOKVIJUMI[0]], "todoist_due": []}, date(2026, 12, 15))
    assert len(agenda.load("2026-12-17")["events"]) == 1
    agenda.add_events(KOLOKVIJUMI, today=date(2026, 12, 15))
    assert len(agenda.load("2026-12-17")["events"]) == 1
    assert len(agenda.load("2026-12-18")["events"]) == 1


def test_one_file_can_carry_several_days():
    entries = agenda.store_days({"days": [
        {"date": "2026-12-17", "events": [KOLOKVIJUMI[0]], "todoist_due": []},
        {"date": "2026-12-18", "events": [KOLOKVIJUMI[1]], "todoist_due": []}]}, date(2026, 12, 15))
    assert [e["date"] for e in entries] == ["2026-12-17", "2026-12-18"]


def test_overdue_todoist_twice_a_day(store):
    agenda.store({"date": "2026-12-15", "events": [], "todoist_due": [
        {"title": "Engleski", "due": "2026-12-14", "overdue": True}]}, date(2026, 12, 15))
    assert agenda.tick(clock(15, 7, 0)) == 0
    assert agenda.tick(clock(15, 9, 0)) == 1
    assert agenda.tick(clock(15, 9, 30)) == 0
    assert agenda.tick(clock(15, 15, 0)) == 1
    assert agenda.tick(clock(15, 16, 0)) == 0
    assert all("kasni" in t for t, _ in store)


def test_week_file_keeps_existing_future_events_and_reminds_on_a_future_day(store):
    today = date(2026, 12, 15)
    agenda.add_events([{"title": "Kolokvijum: Mehanika", "start": "2026-12-19T10:00:00+00:00",
                        "end": "2026-12-19T11:00:00+00:00"}], today=today)
    rows = [{"date": (today + timedelta(days=i)).isoformat(), "todoist_due": [],
             "events": [{"title": f"Dan {i}", "start": f"{(today + timedelta(days=i)).isoformat()}T08:00:00+00:00",
                         "end": f"{(today + timedelta(days=i)).isoformat()}T09:00:00+00:00"}]}
            for i in range(8)]
    stored = agenda.store_days({"days": rows}, today, "Duet")
    assert len(stored) == 8
    titles = [e["title"] for e in agenda.load("2026-12-19")["events"]]
    assert "Kolokvijum: Mehanika" in titles and "Dan 4" in titles
    assert agenda.tick(datetime(2026, 12, 19, 6, 59, tzinfo=TZ)) == 0
    assert agenda.tick(datetime(2026, 12, 19, 7, 0, tzinfo=TZ)) == 1
    assert agenda.tick(datetime(2026, 12, 19, 7, 45, tzinfo=TZ)) == 1
    assert agenda.tick(datetime(2026, 12, 19, 7, 46, tzinfo=TZ)) == 0
    assert "za sat vremena" in store[0][0] and "za 15 minuta" in store[1][0]


def test_card_shows_the_local_time():
    entry = agenda.parse(EVENTS_ONLY)
    local = datetime(2026, 12, 14, 9, tzinfo=TZ).astimezone().strftime("%H:%M")
    assert f"Prvi u {local}: Predavanje" in agenda.card_text(entry)


def test_reminder_shows_the_time_on_the_users_clock(store):
    agenda.store(EVENTS_ONLY, DAY)
    assert agenda.tick(datetime(2026, 12, 14, 10, 0, tzinfo=timezone(timedelta(hours=2)))) == 1
    assert "u 11:00" in store[0][0]


def test_events_are_sorted_by_moment_not_by_text():
    rows = [{"title": "Later", "start": "2026-12-14T09:30:00+00:00"},
            {"title": "Sooner", "start": "2026-12-14T10:00:00+01:00"}]
    assert [e["title"] for e in agenda.parse({"date": "2026-12-14", "events": rows})["events"]] == ["Sooner", "Later"]
    agenda.store({"date": "2026-12-14", "events": rows[:1]}, DAY, source="a")
    entry = agenda.store({"date": "2026-12-14", "events": rows[1:]}, DAY, source="b")
    assert [e["title"] for e in entry["events"]] == ["Sooner", "Later"]


def test_time_without_a_zone_uses_the_offset_of_its_own_day(monkeypatch):
    monkeypatch.setattr(duet, "_now", lambda: datetime(2026, 12, 14, 12, tzinfo=timezone(timedelta(hours=-9))))
    for wall in (datetime(2027, 1, 15, 9), datetime(2027, 7, 15, 9)):
        assert duet.aware(wall.isoformat()).timestamp() == wall.timestamp()
    assert duet.aware("2027-01-15T09:00", TZ) == datetime(2027, 1, 15, 9, tzinfo=TZ)

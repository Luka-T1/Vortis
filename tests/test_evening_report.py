import subprocess
from datetime import datetime, timedelta

import pytest

from core import agenda, evening, focus, health, hold, modes, notify_cache, reports, session_rules, srs
from core.routines import ownership
from plugins import evening_report

NOW = datetime(2026, 12, 20, 21, 0).astimezone()


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(agenda, "PATH", tmp_path / "agenda.json")
    monkeypatch.setattr(focus, "LOG", tmp_path / "focus.json")
    monkeypatch.setattr(srs, "PATH", tmp_path / "cards.json")
    monkeypatch.setattr(health, "PATH", tmp_path / "health.json")
    monkeypatch.setattr(notify_cache, "CACHE", tmp_path / "notify.jsonl")
    monkeypatch.setattr(session_rules, "PATH", tmp_path / "rules.json")
    monkeypatch.setattr(reports, "RESULTS", tmp_path / "results")
    monkeypatch.setattr(evening, "commits", lambda since, folders=None: [])
    hold.use_store(tmp_path / "held.json")
    yield
    hold.use_store(tmp_path / "held.json")


class Player:
    def __init__(self):
        self.cards, self.said = [], []
        self.request_say = self.said.append

    def show_content(self, title, text):
        self.cards.append((title, text))


@pytest.mark.parametrize("n, word", [(1, "poruka"), (2, "poruke"), (5, "poruka"), (11, "poruka"),
                                     (12, "poruka"), (21, "poruka"), (22, "poruke"), (0, "poruka")])
def test_serbian_counting(n, word):
    assert evening.plural(n, "poruka", "poruke", "poruka") == f"{n} {word}"


def test_duration():
    assert [evening.duration(m) for m in (0, 45, 60, 135)] == ["0 min", "45 min", "1 h", "2 h 15 min"]


def test_empty_day_is_said_plainly():
    d = evening.collect(NOW)
    assert d["missing"] == []
    assert evening.spoken(d) == "Ser, za danas nemam ništa zabeleženo. Raspored za sutra još nemam."


def test_full_day(monkeypatch):
    day, nxt = NOW.date(), NOW.date() + timedelta(days=1)
    start = NOW.replace(hour=9)
    agenda.store({"date": day.isoformat(), "events": [
        {"title": "Vežbe iz baza", "start": start.isoformat(), "end": (start + timedelta(hours=2)).isoformat()},
        {"title": "Film", "start": NOW.replace(hour=22).isoformat()}],
        "todoist_due": [{"title": "Izveštaj", "overdue": True}]}, today=day)
    agenda.store({"date": nxt.isoformat(), "events": [
        {"title": "Kolokvijum", "start": (start + timedelta(days=1)).isoformat()}], "todoist_due": []}, today=day)
    modes.enter("study", now=NOW.replace(hour=12).timestamp())
    modes.leave(NOW.replace(hour=14, minute=10).timestamp())
    focus.LOG.write_text(f'{{"{day.isoformat()}": 3}}', encoding="utf-8")
    monkeypatch.setattr(evening, "commits", lambda since, folders=None: [("vortis", 2)])
    monkeypatch.setattr(evening, "_messages", lambda now: ["WhatsApp: Ana"])
    monkeypatch.setattr(evening, "_tasks", lambda since: {"done": ["Istraživanje"], "failed": ["Radar"]})
    health.add_water(500, path=health.PATH)
    d = evening.collect(NOW)
    said, card = evening.spoken(d), evening.markdown(d)
    assert d["missing"] == []
    assert said == ("Ser, danas: učenje 2 h 10 min; 3 pomodora; 1 događaj iz kalendara; izmene u kodu: vortis 2; "
                    "1 završen pozadinski zadatak. Čeka: 1 poruka bez odgovora, 1 neuspeo pozadinski zadatak. "
                    "Sutra: 1 događaj, prvi u 09:00, Kolokvijum.")
    assert "Ana" not in said and "500" not in said          # names and health stay on the card
    for part in ("Učenje 2 h 10 min", "WhatsApp: Ana", "22:00 Film", "kasni 1", "Nije uspelo: Radar", "Voda 500"):
        assert part in card


def test_one_broken_source_does_not_stop_the_report(monkeypatch):
    def broken(now):
        raise OSError("disk")

    monkeypatch.setattr(evening, "_cards", broken)
    d = evening.collect(NOW)
    assert d["missing"] == ["cards"] and "kartice" in evening.markdown(d)
    assert evening.spoken(d)


def test_commits_counts_today_only(tmp_path, monkeypatch):
    monkeypatch.undo()
    repo = tmp_path / "projekat"
    repo.mkdir()

    def git(*args, when=""):
        import os
        env = {**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when} if when else None
        subprocess.run(["git", "-C", str(repo), "-c", "user.name=T", "-c", "user.email=t@t",
                        "-c", "commit.gpgsign=false", *args], check=True, capture_output=True, env=env)

    git("init")
    git("commit", "--allow-empty", "-m", "a", when=(NOW - timedelta(days=1)).isoformat())
    git("commit", "--allow-empty", "-m", "b", when=NOW.isoformat())
    since = NOW.replace(hour=0)
    assert evening.commits(since, [repo, repo, tmp_path / "nema"]) == [("projekat", 1)]


def test_scheduled_report_is_shown_not_read_and_waits_in_study_mode():
    p = Player()
    evening_report._work(p)
    assert len(p.cards) == 1 and p.said == [evening_report.SHOWN]
    assert p.cards[0][1].startswith("Ser,")
    modes.enter("study")
    evening_report._work(p)
    assert len(p.said) == 1 and len(p.cards) == 2
    assert modes.leave()[2][0]["source"] == evening.TITLE


def test_scheduled_report_is_silent_in_quiet_session():
    session_rules.set_quiet(True)
    p = Player()
    evening_report._work(p)
    assert p.cards and not p.said


def test_on_demand_answers_even_in_study_mode():
    modes.enter("study")
    p = Player()
    assert evening_report.run({}, player=p) == evening_report.SHOWN and p.cards and not p.said
    assert "Ser," in evening_report.run({"read": True}, player=p)


def test_routine_belongs_to_vortis():
    assert ownership.key_for_builtin("evening_report") == "evening_report"
    assert ownership.builtin_runs_here("evening_report")


def test_routine_is_added_once_at_21(tmp_path, monkeypatch):
    from core import away, optimizer
    from core.routines import desktop, engine

    monkeypatch.setattr(desktop, "_engine", None)
    monkeypatch.setattr(desktop, "routines_path", lambda: tmp_path / "routines.json")
    monkeypatch.setattr(engine.RoutineEngine, "start", lambda self: None)
    monkeypatch.setattr(away, "start", lambda **k: None)
    monkeypatch.setattr(optimizer, "start", lambda **k: None)
    desktop.attach(object(), log=lambda t: None)
    monkeypatch.setattr(desktop, "_engine", None)
    eng = desktop.attach(object(), log=lambda t: None)
    found = [r for r in eng.list() if r.get("builtin") == "evening_report"]
    assert len(found) == 1 and found[0]["trigger"]["rule"]["time"] == "21:00" and eng.catches_up(found[0])

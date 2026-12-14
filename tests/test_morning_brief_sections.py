from datetime import datetime, timedelta

import pytest

from core import agenda, attention, duet_bridge, duet_selftest
from plugins import morning_brief as mb


@pytest.fixture(autouse=True)
def isolated(tmp_path, monkeypatch):
    monkeypatch.setattr(mb, "PRIORITIES", tmp_path / "none.md")
    monkeypatch.setattr(mb, "_extras", lambda: "")
    monkeypatch.setattr(mb.profile, "load", lambda: "")
    monkeypatch.setattr(agenda, "PATH", tmp_path / "agenda.json")
    monkeypatch.setattr(duet_selftest, "_state_path", lambda: tmp_path / "selftest.json")
    monkeypatch.setattr(duet_bridge, "poller_alive", lambda: True)
    monkeypatch.setattr(attention, "gather", lambda now=None: [])


def stored_agenda():
    today = datetime.now().astimezone().date().isoformat()
    agenda.store({"date": today,
                  "events": [{"title": "Predavanje", "start": f"{today}T09:00:00"}],
                  "todoist_due": [{"title": "Izveštaj", "due": today, "overdue": True}]})


def test_prompt_without_data_has_only_status_and_empty_reply():
    text = mb._prompt("English", False)
    assert "Agenda:" not in text
    assert "Needs your reply: nothing" in text
    assert "no Duet self-test has run yet" in text and "inbox poller running" in text


def test_prompt_with_agenda_reply_and_status(monkeypatch):
    stored_agenda()
    now = datetime.now().astimezone()
    monkeypatch.setattr(attention, "gather", lambda n=None: [
        {"source": "poruka", "title": f"whatsapp: Ana{i}", "detail": "", "when": now - timedelta(hours=5 - i)}
        for i in range(5)])
    duet_selftest._save({"status": "failed", "problems": ["inbox poller is not running"],
                         "started": now.isoformat()})
    text = mb._prompt("English", False)
    assert "09:00 Predavanje" in text and "Todoist: 1 due, 1 overdue" in text
    assert "Needs your reply: 5 waiting" in text and "Ana0" in text and "Ana2" in text and "Ana3" not in text
    assert "FAILED" in text and "inbox poller is not running" in text


def test_sections_survive_failures(monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("x")

    monkeypatch.setattr(attention, "gather", boom)
    monkeypatch.setattr(agenda, "load", boom)
    monkeypatch.setattr(duet_selftest, "status_line", boom)
    assert mb._sections() == ""
    assert "Agenda" not in mb._prompt("English", False)


def test_status_line_variants(monkeypatch):
    duet_selftest._save({"status": "ok", "started": datetime.now().astimezone().isoformat()})
    assert "passed" in duet_selftest.status_line()
    monkeypatch.setattr(duet_bridge, "poller_alive", lambda: False)
    assert "NOT running" in duet_selftest.status_line()

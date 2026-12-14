from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from core import attention, github_inbox, notify_cache, outbox

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def sources(monkeypatch):
    monkeypatch.setattr(notify_cache, "unanswered", lambda now=None: [
        {"app": "whatsapp", "who": "Marko", "text": "gde si", "kind": "dm",
         "time": (NOW - timedelta(hours=2)).isoformat()},
        {"app": "linkedin", "who": "Ivan", "text": "pozdrav", "kind": "dm",
         "time": (NOW - timedelta(minutes=10)).isoformat()}])
    monkeypatch.setattr(github_inbox, "items", lambda: [
        {"kind": "review", "repo": "me/app", "title": "Fix login", "when": NOW - timedelta(hours=5)}])
    monkeypatch.setattr(outbox, "pending", lambda: None)
    monkeypatch.setattr(attention.confirm, "pending_key", lambda: "")


def test_merge_and_sort_oldest_first():
    items = attention.gather(NOW)
    assert [i["source"] for i in items] == ["github", "poruka", "poruka"]
    assert items[0]["detail"] == "Fix login"


def test_draft_included_with_its_age(monkeypatch):
    draft = SimpleNamespace(to="Ana", text="vidimo se", created=(NOW - timedelta(hours=1)).timestamp())
    monkeypatch.setattr(outbox, "pending", lambda: draft)
    items = attention.gather(NOW)
    assert [i["source"] for i in items] == ["github", "poruka", "nacrt", "poruka"]


def test_other_confirmation_included(monkeypatch):
    monkeypatch.setattr(attention.confirm, "pending_key", lambda: "shutdown")
    monkeypatch.setattr(attention.confirm, "pending_title", lambda: "Gašenje računara")
    assert attention.gather(NOW)[-1]["source"] == "potvrda"


def test_spoken_top_three_and_rest():
    items = attention.gather(NOW) + attention.gather(NOW)[:1]
    text = attention.spoken(items, NOW)
    assert "Čeka vaš odgovor: 4" in text and "još 1" in text
    assert text.count("(") == 3


def test_empty(monkeypatch):
    monkeypatch.setattr(notify_cache, "unanswered", lambda now=None: [])
    monkeypatch.setattr(github_inbox, "items", lambda: [])
    spoken, title, body = attention.report(NOW)
    assert "Ništa ne čeka" in spoken and "Ništa" in body
    assert attention.count(NOW) == 0


def test_card_has_ages():
    title, body = attention.card(attention.gather(NOW), NOW)
    assert "5 h" in body and "10 min" in body and title.startswith("ŠTA TRAŽI")

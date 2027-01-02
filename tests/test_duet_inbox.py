from datetime import datetime, timedelta, timezone

import pytest

from core import duet_bridge as duet
from plugins import duet_inbox


@pytest.fixture(autouse=True)
def base(tmp_path, monkeypatch):
    folder = tmp_path / "duet"
    (folder / duet.DONE).mkdir(parents=True)
    monkeypatch.setenv("DUET_DIR", str(folder))
    monkeypatch.setattr("core.duet_home.ENV_FILES", ())
    monkeypatch.setattr(duet, "_pending_log", duet.deque(maxlen=50))
    monkeypatch.setattr(duet_inbox, "_show", lambda info, player: None)
    return folder


def put(base, name, meta, body):
    (base / duet.DONE / name).write_text(duet.build_document(meta, body), encoding="utf-8")


def stamp(hours_ago):
    return (datetime.now(timezone.utc) - timedelta(hours=hours_ago)).isoformat()


def test_empty_inbox_says_so(base):
    assert "not reported" in duet_inbox.run({})


def test_lists_newest_first_and_uses_speak_field(base):
    put(base, "a.md", {"id": "a", "type": "result", "created": stamp(5)}, "# Old one\n\nFirst text.")
    put(base, "b.md", {"id": "b", "type": "result", "created": stamp(1), "speak": "Gotovo je."}, "# New one\n\nBody.")
    put(base, "c.md", {"id": "c", "type": "log", "created": stamp(0)}, "# Not a result")
    out = duet_inbox.run({"count": 5})
    assert out.index("New one") < out.index("Old one")
    assert "Gotovo je." in out and "Not a result" not in out


def test_morning_result_needs_today_and_brief_marker(base):
    put(base, "m1.md", {"id": "20261214-0700_jutarnji-pregled", "type": "result", "created": stamp(0)}, "# Jutro\n\nTekst.")
    put(base, "m2.md", {"id": "x", "type": "result", "brief": True, "created": stamp(30)}, "# Juce")
    put(base, "m3.md", {"id": "y", "type": "result", "created": stamp(0)}, "# Obican")
    found = duet.morning_result()
    assert found and found["id"].endswith("jutarnji-pregled")


def test_morning_result_none_when_folder_missing(monkeypatch):
    monkeypatch.delenv("DUET_DIR")
    assert duet.morning_result() is None and duet_inbox.run({}).startswith("Duet has not")


def test_brief_extras_include_the_duet_morning_result(base):
    from plugins import morning_brief

    put(base, "m1.md", {"id": "20261214-0700_jutarnji-pregled", "type": "result", "created": stamp(0),
                        "speak": "Danas imas rok u 14h."}, "# Jutro\n\nTekst.")
    assert "Duet's morning report" in morning_brief._extras()
    assert "Danas imas rok u 14h." in morning_brief._extras()


def test_brief_extras_skip_duet_without_a_morning_result(base):
    from plugins import morning_brief

    put(base, "o.md", {"id": "x", "type": "result", "created": stamp(0)}, "# Obican")
    assert "Duet" not in morning_brief._extras()

import json
from datetime import date, datetime, timedelta, timezone

import pytest

from core import agenda, duet_bridge as duet

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 12, 15, 10, tzinfo=TZ)
TEXT = "Čačak, đak, šešir, žuto, ćao ČĆŽŠĐ"


@pytest.fixture(autouse=True)
def bridge(tmp_path, monkeypatch):
    base = tmp_path / "duet"
    for sub in (duet.INBOX, duet.OUTBOX, duet.DONE, duet.LOG_DIR):
        (base / sub).mkdir(parents=True)
    monkeypatch.setenv("DUET_DIR", str(base))
    monkeypatch.setattr("core.duet_home.ENV_FILES", ())
    monkeypatch.setattr(duet, "HOME", tmp_path / "home")
    monkeypatch.setattr(duet, "LEDGER", tmp_path / "home" / "duet_ledger.json")
    monkeypatch.setattr(duet, "_pending_log", duet.deque(maxlen=50))
    monkeypatch.setattr(duet, "_warned", set())
    monkeypatch.setattr(duet, "_bad_files", set())
    monkeypatch.setattr(agenda, "PATH", tmp_path / "home" / "agenda.json")
    return base


def test_outbox_round_trip_keeps_serbian_letters(bridge):
    item_id = duet.send_to_duet("request", TEXT, "Telo: " + TEXT, now=NOW)
    raw = (bridge / duet.OUTBOX / f"{item_id}.md").read_bytes()
    assert TEXT.encode("utf-8") in raw
    meta, body = duet.parse_document(raw.decode("utf-8"))
    assert meta["id"] == item_id and TEXT in body


def test_document_round_trip_with_title_in_meta():
    text = duet.build_document({"id": "a", "title": TEXT, "type": "note"}, TEXT)
    meta, body = duet.parse_document(text)
    assert meta["title"] == TEXT and body == TEXT


def test_daily_log_keeps_serbian_letters(bridge):
    duet.log_event("info", TEXT, NOW)
    duet.log_event("info", TEXT, NOW)
    path = next((bridge / duet.LOG_DIR).glob("*.md"))
    data = path.read_bytes().decode("utf-8")
    assert data.count(TEXT) == 2


def test_inbox_file_with_bom_and_crlf_is_read(bridge):
    text = "---\r\nid: x1\r\nfrom: duet\r\ntype: result\r\npriority: normal\r\n---\r\n\r\n# " + TEXT + "\r\n"
    path = bridge / duet.INBOX / "x1.md"
    path.write_bytes(b"\xef\xbb\xbf" + text.encode("utf-8"))
    assert duet.process_file(path, bridge / duet.DONE)
    meta, body = duet.parse_document(duet.read_text(bridge / duet.DONE / "x1.md"))
    assert TEXT in body


def test_inbox_file_in_cp1250_is_read_without_loss(bridge):
    text = "---\nid: x2\nfrom: duet\ntype: result\n---\n\n# " + TEXT + "\n"
    path = bridge / duet.INBOX / "x2.md"
    path.write_bytes(text.encode("cp1250"))
    assert duet.process_file(path, bridge / duet.DONE)
    assert TEXT in duet.read_text(bridge / duet.DONE / "x2.md")


def test_results_listing_reads_serbian_titles(bridge):
    text = duet.build_document({"id": "r1", "from": "duet", "type": "result",
                                "created": NOW.isoformat()}, "# " + TEXT)
    (bridge / duet.DONE / "r1.md").write_bytes(text.encode("utf-8"))
    items = duet.recent_results()
    assert items and TEXT in items[0]["title"]


def test_agenda_round_trip_keeps_serbian_letters(tmp_path):
    entry = agenda.store({"date": "2026-12-14", "events": [{"title": TEXT, "start": "2026-12-14T09:00:00+01:00"}],
                          "todoist_due": [{"title": TEXT, "due": "2026-12-14"}]},
                         today=date(2026, 12, 14))
    raw = agenda.PATH.read_bytes().decode("utf-8")
    assert TEXT[:20] in raw and "\\u" not in raw
    assert json.loads(raw)["days"]["2026-12-14"]["events"][0]["title"] == entry["events"][0]["title"]
    assert agenda.load("2026-12-14")["events"][0]["title"] == TEXT[:100]

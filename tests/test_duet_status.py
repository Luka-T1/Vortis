from datetime import datetime, timedelta, timezone

import pytest

from core import duet_bridge as duet, duet_status

TZ = timezone(timedelta(hours=1))
NOW = datetime(2026, 12, 15, 9, 0, tzinfo=TZ)


@pytest.fixture(autouse=True)
def bridge(tmp_path, monkeypatch):
    base = tmp_path / "duet"
    base.mkdir()
    monkeypatch.setenv("DUET_DIR", str(base))
    monkeypatch.setattr("core.duet_home.ENV_FILES", ())
    monkeypatch.setattr(duet, "HOME", tmp_path / "home")
    monkeypatch.setattr(duet, "LEDGER", tmp_path / "home" / "duet_ledger.json")
    monkeypatch.setattr(duet, "_pending_log", duet.deque(maxlen=50))
    monkeypatch.setattr(duet, "_warned", set())
    monkeypatch.setattr(duet, "_bad_files", set())
    monkeypatch.setattr(duet_status, "_cache", [0.0, None])
    return base


def test_no_answer_has_a_sensible_text():
    text, ok, note = duet_status.line(NOW)
    assert text == "Duet: još nema odgovora"
    assert ok and "nijedan" in note


def test_fresh_answer_shows_real_clock_time():
    text, ok, note = duet_status.line(NOW, NOW - timedelta(minutes=20))
    assert text == "Duet: poslednji odgovor 08:40" and ok and note == "pre 20 min"


def test_warning_after_ninety_minutes():
    assert duet_status.line(NOW, NOW - timedelta(minutes=90))[1] is True
    text, ok, note = duet_status.line(NOW, NOW - timedelta(minutes=91))
    assert ok is False and "90 min" in note


def test_answer_from_another_day_shows_the_date():
    text, ok, _ = duet_status.line(NOW, NOW - timedelta(days=1, hours=2))
    assert text == "Duet: poslednji odgovor 14.12. 07:00" and ok is False


def test_record_keeps_the_newest_and_never_the_future():
    duet_status.record({"created": "2026-12-15T08:00:00+01:00"}, now=NOW)
    duet_status.record({"created": "2026-12-15T07:00:00+01:00"}, now=NOW)
    assert duet_status.last_answer() == datetime(2026, 12, 15, 8, 0, tzinfo=TZ)
    duet_status._cache[0] = 0.0
    duet_status.record({"created": "2026-12-16T08:00:00+01:00"}, now=NOW)
    assert duet_status.last_answer() == NOW


def test_processed_file_updates_last_answer(bridge, monkeypatch):
    monkeypatch.setattr(duet, "on_answer", [duet_status.record])
    inbox = bridge / duet.INBOX
    inbox.mkdir()
    done = bridge / duet.DONE
    done.mkdir()
    path = inbox / "20261215-0805_result-x.md"
    path.write_text("---\nid: 20261215-0805_result-x\nfrom: duet\ntype: result\ncreated: 2026-12-14T08:05:00+01:00\n---\n\nGotovo.\n",
                    encoding="utf-8")
    assert duet.process_file(path, done, None) is True
    assert duet_status.last_answer() == datetime(2026, 12, 14, 8, 5, tzinfo=TZ)


def test_falls_back_to_newest_done_file(bridge):
    done = bridge / duet.DONE
    done.mkdir()
    (done / "20261214-1252_pong.md").write_text("x", encoding="utf-8")
    assert duet_status.last_answer() is not None

from datetime import datetime, timedelta, timezone

import pytest

from core import duet_bridge as duet
from core import duet_selftest as st, duet_start

T0 = datetime(2026, 12, 14, 8, 45, tzinfo=timezone.utc)


class Alive:
    class thread:
        @staticmethod
        def is_alive():
            return True


class Dead:
    thread = None


@pytest.fixture(autouse=True)
def bridge(tmp_path, monkeypatch):
    base = tmp_path / "duet"
    base.mkdir()
    monkeypatch.setenv("DUET_DIR", str(base))
    monkeypatch.delenv("DUET_SELFTEST_MINUTES", raising=False)
    monkeypatch.setattr("core.duet_home.ENV_FILES", ())
    monkeypatch.setattr(duet, "HOME", tmp_path / "home")
    monkeypatch.setattr(duet, "LEDGER", tmp_path / "home" / "duet_ledger.json")
    monkeypatch.setattr(duet, "_pending_log", duet.deque(maxlen=50))
    monkeypatch.setattr(duet, "_warned", set())
    monkeypatch.setattr(duet, "_poller", Alive)
    alerts = []
    monkeypatch.setattr(duet, "_sinks", {"card": None, "notify": lambda text, priority: alerts.append((text, priority))})
    return alerts


def _log_text(base_dir):
    return "\n".join(p.read_text(encoding="utf-8") for p in (base_dir / duet.LOG_DIR).glob("*.md"))


def _answer(item_id):
    data = duet._ledger()
    data["sent"][item_id]["status"] = "answered"
    duet._save_ledger(data)


def test_run_writes_ping_and_pending_state(bridge, tmp_path):
    item_id = st.run(T0)
    meta, _ = duet.parse_document((tmp_path / "duet" / duet.OUTBOX / f"{item_id}.md").read_text(encoding="utf-8"))
    assert meta["type"] == "ping"
    state = st._load()
    assert state["status"] == "pending" and state["id"] == item_id
    assert duet.aware(state["deadline"]) == T0 + timedelta(minutes=30)
    assert bridge == []


def test_reply_in_time_passes_with_log_line_only(bridge, tmp_path):
    item_id = st.run(T0)
    assert st.check(T0 + timedelta(minutes=5)) is None
    _answer(item_id)
    assert st.check(T0 + timedelta(minutes=10)) == "ok"
    assert st._load()["status"] == "ok"
    assert bridge == []
    assert "samotest: ok" in _log_text(tmp_path / "duet")


def test_no_reply_fails_with_alert_and_log(bridge, tmp_path):
    st.run(T0)
    assert st.check(T0 + timedelta(minutes=29)) is None
    assert st.check(T0 + timedelta(minutes=31)) == "failed"
    assert len(bridge) == 1 and bridge[0][1] == "high" and "samotest nije prošao" in bridge[0][0]
    assert "samotest: FAILED" in _log_text(tmp_path / "duet")
    assert st.check(T0 + timedelta(minutes=40)) is None


def test_timeout_is_configurable(monkeypatch):
    monkeypatch.setenv("DUET_SELFTEST_MINUTES", "5")
    st.run(T0)
    assert st.check(T0 + timedelta(minutes=4)) is None
    assert st.check(T0 + timedelta(minutes=6)) == "failed"
    monkeypatch.setenv("DUET_SELFTEST_MINUTES", "junk")
    assert st.timeout_minutes() == 30


def test_unreachable_folder_fails_without_ping(bridge, monkeypatch, tmp_path):
    monkeypatch.setenv("DUET_DIR", str(tmp_path / "gone"))
    assert st.run(T0) is None
    assert len(bridge) == 1 and "not reachable" in bridge[0][0]
    assert st._load()["status"] == "failed"


def test_dead_poller_fails(bridge, monkeypatch):
    monkeypatch.setattr(duet, "_poller", Dead)
    assert st.run(T0) is None
    assert "poller is not running" in bridge[0][0]


def test_stale_pending_is_skipped_quietly(bridge):
    st.run(T0)
    assert st.check(T0 + timedelta(hours=8)) == "stale"
    assert bridge == []


def test_poller_alive_reflects_started_poller(monkeypatch):
    monkeypatch.setattr(duet, "_poller", None)
    assert duet.poller_alive() is False
    monkeypatch.setattr(duet, "_poller", Alive)
    assert duet.poller_alive() is True


def test_poller_loop_runs_check(monkeypatch):
    calls = []
    monkeypatch.setattr(st, "check", lambda *a: calls.append(1))
    monkeypatch.setattr(duet, "poll_once", lambda notify=None: 0)
    monkeypatch.setattr(duet, "on_answer", [])
    monkeypatch.setattr(duet, "on_poll", [])
    monkeypatch.setattr(duet, "start", lambda notify, interval: notify)
    assert duet_start.start("card") == "card" and duet.on_answer
    poller = duet.Poller(interval=0)
    poller.stop_event.set()
    poller.stop_event.clear()
    original_wait = poller.stop_event.wait
    poller.stop_event.wait = lambda t: (poller.stop_event.set(), original_wait(0))[1]
    poller._run()
    assert calls == [1]

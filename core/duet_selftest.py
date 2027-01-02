from __future__ import annotations

import json
from datetime import datetime, timedelta

from core import duet_bridge
from core.files import atomic_write

DEFAULT_MINUTES = 30
STALE_AFTER = timedelta(hours=3)
STATE_NAME = "duet_selftest.json"


def _state_path():
    return duet_bridge.HOME / STATE_NAME


def timeout_minutes() -> int:
    raw = duet_bridge._read_env_value("DUET_SELFTEST_MINUTES")
    try:
        value = int(raw)
    except ValueError:
        return DEFAULT_MINUTES
    return max(1, min(720, value))


def _load() -> dict:
    try:
        data = json.loads(_state_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(data: dict) -> None:
    try:
        _state_path().parent.mkdir(parents=True, exist_ok=True)
        atomic_write(_state_path(), json.dumps(data, ensure_ascii=False, indent=1))
    except OSError as e:
        duet_bridge._warn_once("selftest", f"self-test state not saved: {e}")


def _alert(text: str) -> None:
    sink = duet_bridge._sinks.get("notify")
    if sink is None:
        duet_bridge._log(text)
        return
    try:
        sink(text, "high")
    except Exception as e:
        duet_bridge._log(f"self-test alert failed: {e!r}")


def _fail(data: dict, problems: list[str], now: datetime) -> None:
    data["status"] = "failed"
    data["problems"] = problems
    _save(data)
    detail = "; ".join(problems)
    duet_bridge.log_event("samotest", f"FAILED {detail}", now)
    _alert(f"Duet samotest nije prošao: {detail}")


def _pass(data: dict, now: datetime) -> None:
    data["status"] = "ok"
    _save(data)
    duet_bridge.log_event("samotest", f"ok {data.get('id')} answered", now)


def run(now: datetime | None = None) -> str | None:
    moment = now or duet_bridge._now()
    previous = _load()
    if previous.get("status") == "pending":
        check(moment)
    data = {"status": "pending", "started": moment.isoformat()}
    problems = []
    if not duet_bridge.available():
        problems.append("Duet folder is not reachable")
    if not duet_bridge.poller_alive():
        problems.append("inbox poller is not running")
    if problems:
        _fail(data, problems, moment)
        return None
    data["id"] = duet_bridge.send_to_duet(
        "ping", "samotest", "Daily self-test from Vortis. Reply with a result and reply_to set to this id.",
        priority="low", now=moment)
    data["deadline"] = (moment + timedelta(minutes=timeout_minutes())).isoformat()
    _save(data)
    return data["id"]


def check(now: datetime | None = None) -> str | None:
    data = _load()
    if data.get("status") != "pending" or not data.get("id"):
        return None
    moment = now or duet_bridge._now()
    deadline = duet_bridge.aware(data.get("deadline"))
    if deadline is None:
        data["status"] = "invalid"
        _save(data)
        return None
    with duet_bridge._lock:
        entry = duet_bridge._ledger()["sent"].get(data["id"], {})
    if entry.get("status") == "answered":
        _pass(data, moment)
        return "ok"
    if moment < deadline:
        return None
    if moment - deadline > STALE_AFTER:
        data["status"] = "stale"
        _save(data)
        duet_bridge.log_event("samotest", f"skipped {data['id']}, Vortis was not running", moment)
        return "stale"
    problems = [f"no reply to {data['id']} within {timeout_minutes()} min"]
    if data["id"] in duet_bridge._ledger()["pending"]:
        problems.append("ping was never delivered to the folder")
    if not duet_bridge.poller_alive():
        problems.append("inbox poller is not running")
    _fail(data, problems, moment)
    return "failed"


def status_line() -> str:
    data = _load()
    status = data.get("status")
    started = duet_bridge.aware(data.get("started"))
    when = f" ({started.astimezone().strftime('%d.%m. %H:%M')})" if started else ""
    if status == "ok":
        result = f"last Duet self-test passed{when}"
    elif status == "failed":
        result = f"last Duet self-test FAILED{when}: " + "; ".join(data.get("problems") or ["unknown"])
    elif status == "pending":
        result = f"Duet self-test is waiting for an answer{when}"
    elif status in ("stale", "invalid"):
        result = f"last Duet self-test did not complete{when}"
    else:
        result = "no Duet self-test has run yet"
    poller = "inbox poller running" if duet_bridge.poller_alive() else "inbox poller NOT running"
    return f"{result}; {poller}"

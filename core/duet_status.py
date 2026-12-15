from __future__ import annotations

import time
from datetime import datetime, timedelta

from core import duet_bridge

WARN_AFTER = timedelta(minutes=90)
SCAN_LIMIT = 20
CACHE_SECONDS = 30.0

_cache: list = [0.0, None]


def record(meta: dict, source=None, now: datetime | None = None) -> None:
    moment = now or duet_bridge._now()
    stamp = duet_bridge.aware(meta.get("created"))
    if stamp is None and source is not None:
        try:
            stamp = datetime.fromtimestamp(source.stat().st_mtime).astimezone()
        except OSError:
            stamp = None
    stamp = min(stamp or moment, moment)
    with duet_bridge._lock:
        ledger = duet_bridge._ledger()
        old = duet_bridge.aware(ledger.get("last_answer"))
        if old is None or stamp > old:
            ledger["last_answer"] = stamp.isoformat()
            duet_bridge._save_ledger(ledger)
    _cache[0] = 0.0


def _from_done() -> datetime | None:
    try:
        done = duet_bridge._folder(duet_bridge.DONE)
        names = sorted(p for p in done.iterdir() if p.suffix.lower() == ".md" and not p.name.startswith("."))
    except (duet_bridge.DuetUnavailable, OSError):
        return None
    best = None
    for path in names[-SCAN_LIMIT:]:
        try:
            when = datetime.fromtimestamp(path.stat().st_mtime).astimezone()
        except OSError:
            continue
        best = when if best is None or when > best else best
    return best


def last_answer() -> datetime | None:
    if time.monotonic() - _cache[0] < CACHE_SECONDS and _cache[0] > 0:
        return _cache[1]
    with duet_bridge._lock:
        stamp = duet_bridge.aware(duet_bridge._ledger().get("last_answer"))
    stamp = stamp or _from_done()
    _cache[0], _cache[1] = time.monotonic(), stamp
    return stamp


def _age(delta: timedelta) -> str:
    minutes = max(0, int(delta.total_seconds() // 60))
    hours, rest = divmod(minutes, 60)
    return f"{hours} h {rest:02d} min" if hours else f"{rest} min"


def line(now: datetime | None = None, last: datetime | None = None) -> tuple[str, bool, str]:
    moment = (now or datetime.now().astimezone()).astimezone()
    stamp = last if last is not None else last_answer()
    if stamp is None:
        return "Duet: još nema odgovora", True, "nije stigao nijedan odgovor"
    stamp = stamp.astimezone(moment.tzinfo)
    when = stamp.strftime("%H:%M") if stamp.date() == moment.date() else stamp.strftime("%d.%m. %H:%M")
    text = f"Duet: poslednji odgovor {when}"
    age = moment - stamp
    if age > WARN_AFTER:
        return text, False, f"pre {_age(age)}, Duet ćuti duže od 90 min"
    return text, True, f"pre {_age(age)}"

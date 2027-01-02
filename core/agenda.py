from __future__ import annotations

import json
import threading
from datetime import date, datetime, time as dtime, timedelta, timezone
from pathlib import Path
from typing import Callable

from core import duet_bridge
from core.files import atomic_write
from core.routines import ownership

PATH = duet_bridge.HOME / "agenda.json"
LEADS = (60, 15)
LATE = timedelta(minutes=5)
KEEP_DAYS = 7
TITLE_LIMIT = 100
MAX_ITEMS = 60
WINDOWS = {"jutro": (dtime(8, 0), dtime(12, 0)), "popodne": (dtime(14, 0), dtime(18, 0))}

Sink = Callable[[str, str], None]

_lock = threading.RLock()
_sink: Sink | None = None


def bind(sink: Sink | None) -> None:
    global _sink
    _sink = sink


def _text(value) -> str:
    return " ".join(str(value or "").split())[:TITLE_LIMIT]


def _day(value) -> str:
    if isinstance(value, datetime):
        return value.date().isoformat()
    if isinstance(value, date):
        return value.isoformat()
    try:
        return date.fromisoformat(str(value).strip()).isoformat()
    except ValueError:
        raise ValueError("agenda needs 'date' as YYYY-MM-DD") from None


def parse(meta: dict) -> dict:
    day = _day(meta.get("date"))
    events_raw = meta.get("events") or []
    todo_raw = meta.get("todoist_due") or []
    if not isinstance(events_raw, list) or not isinstance(todo_raw, list):
        raise ValueError("agenda 'events' and 'todoist_due' must be lists")
    events = []
    for row in events_raw[:MAX_ITEMS]:
        if not isinstance(row, dict):
            continue
        start = duet_bridge.aware(row.get("start"))
        title = _text(row.get("title"))
        if start is None or not title:
            continue
        end = duet_bridge.aware(row.get("end"))
        item = {"title": title, "start": start.isoformat(), "end": end.isoformat() if end else ""}
        origin = _text(row.get("src"))
        if origin:
            item["src"] = origin
        events.append(item)
    events.sort(key=_identity)
    todo = []
    for row in todo_raw[:MAX_ITEMS]:
        if not isinstance(row, dict) or not _text(row.get("title")):
            continue
        todo.append({"title": _text(row.get("title")), "due": _text(row.get("due")),
                     "overdue": row.get("overdue") is True})
    return {"date": day, "events": events, "todoist_due": todo}


def _read() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"days": {}, "fired": []}
    if not isinstance(data, dict):
        return {"days": {}, "fired": []}
    data.setdefault("days", {})
    data.setdefault("fired", [])
    return data


def _write(data: dict) -> None:
    try:
        PATH.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(PATH, json.dumps(data, ensure_ascii=False, indent=1))
    except OSError:
        pass


def _identity(event: dict) -> tuple:
    return (datetime.fromisoformat(event["start"]).astimezone(timezone.utc), event["title"].casefold())


def _merge_events(old: list, new: list, source: str) -> list:
    kept = [e for e in old if e.get("src") and e["src"] != source]
    seen = {_identity(e) for e in new}
    merged = list(new) + [e for e in kept if _identity(e) not in seen]
    merged.sort(key=_identity)
    return merged


def store(meta: dict, today: date | None = None, source: str = "") -> dict:
    entry = parse(meta)
    if source:
        entry["events"] = [{**e, "src": source} for e in entry["events"]]
    limit = ((today or date.today()) - timedelta(days=KEEP_DAYS)).isoformat()
    with _lock:
        data = _read()
        before = data["days"].get(entry["date"]) or {"events": []}
        entry["events"] = _merge_events(before.get("events", []), entry["events"], source)
        data["days"][entry["date"]] = entry
        data["days"] = {d: v for d, v in data["days"].items() if d >= limit}
        data["fired"] = [k for k in data["fired"] if k.split("|", 1)[0] >= limit]
        _write(data)
    return entry


def store_days(meta: dict, today: date | None = None, source: str = "") -> list[dict]:
    rows = meta.get("days")
    if not isinstance(rows, list) or not rows:
        return [store(meta, today, source)]
    return [store(row, today, source) for row in rows[:14] if isinstance(row, dict)]


def add_events(rows: list, source: str = "calendar", today: date | None = None) -> list[dict]:
    by_day: dict[str, list] = {}
    for row in rows:
        start = duet_bridge.aware(row.get("start")) if isinstance(row, dict) else None
        if start is not None:
            by_day.setdefault(start.astimezone().date().isoformat(), []).append(row)
    out = []
    with _lock:
        for day, items in sorted(by_day.items()):
            current = (_read()["days"].get(day) or {"todoist_due": []})
            entry = store({"date": day, "events": items, "todoist_due": current.get("todoist_due", [])}, today, source)
            out.append(entry)
    return out


def load(day: date | str | None = None) -> dict | None:
    key = day if isinstance(day, str) else (day or date.today()).isoformat()
    with _lock:
        return _read()["days"].get(key)


def card_text(entry: dict) -> str:
    events = entry["events"]
    parts = [f"Događaja: {len(events)}."]
    if events:
        first = datetime.fromisoformat(events[0]["start"]).astimezone().strftime("%H:%M")
        parts.append(f"Prvi u {first}: {events[0]['title']}.")
    todo = entry["todoist_due"]
    if todo:
        late = sum(1 for t in todo if t["overdue"])
        parts.append(f"Todoist: {len(todo)} za danas" + (f", {late} kasni." if late else "."))
    return " ".join(parts)


def _say(text: str, title: str) -> None:
    sink = _sink
    if sink is None:
        return
    try:
        sink(text, title)
    except Exception:
        pass


def _claim(data: dict, key: str) -> bool:
    if key in data["fired"]:
        return False
    data["fired"].append(key)
    return True


def due_reminders(entry: dict, fired: list[str], now: datetime) -> list[tuple[str, str, str]]:
    out = []
    for event in entry["events"]:
        start = datetime.fromisoformat(event["start"])
        if start.tzinfo is None:
            start = start.astimezone()
        for lead in LEADS:
            moment = start - timedelta(minutes=lead)
            key = f"{entry['date']}|{event['start']}|{event['title']}|{lead}"
            if key in fired or not (timedelta(0) <= now - moment <= LATE) or now >= start:
                continue
            clock = start.astimezone(now.tzinfo).strftime("%H:%M")
            when = "za sat vremena" if lead == 60 else f"za {lead} minuta"
            out.append((key, f"Ser, {when}: {event['title']}, u {clock}.", "PODSETNIK"))
    return out


def due_todoist(entry: dict, fired: list[str], now: datetime) -> list[tuple[str, str, str]]:
    todo = entry["todoist_due"]
    if not todo:
        return []
    local = now.time()
    out = []
    for name, (lo, hi) in WINDOWS.items():
        key = f"{entry['date']}|todoist|{name}"
        if key in fired or not (lo <= local < hi):
            continue
        late = [t for t in todo if t["overdue"]]
        head = f"Ser, imate {len(todo)} Todoist zadataka za danas"
        head += f", od kojih {len(late)} kasni." if late else "."
        names = "; ".join(t["title"] for t in (late or todo)[:3])
        out.append((key, f"{head} {names}.", "TODOIST"))
    return out


def tick(now: datetime | None = None) -> int:
    moment = now or datetime.now().astimezone()
    today = moment.date()
    days = [today.isoformat(), (today + timedelta(days=1)).isoformat()]
    with _lock:
        data = _read()
        due: list[tuple[str, str, str]] = []
        seen: set[str] = set()
        for day in days:
            entry = data["days"].get(day)
            if entry is None:
                continue
            found = due_reminders(entry, data["fired"], moment)
            if day == days[0] and ownership.vortis_runs("todoist_overdue"):
                found += due_todoist(entry, data["fired"], moment)
            for key, text, title in found:
                if "|todoist|" not in key:
                    identity = key.split("|", 1)[1]
                    if identity in seen or any(k.split("|", 1)[1:] == [identity] for k in data["fired"]):
                        continue
                    seen.add(identity)
                due.append((key, text, title))
        for key, _, _ in due:
            _claim(data, key)
        if due:
            _write(data)
    for _, text, title in due:
        _say(text, title)
    return len(due)

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from core.files import atomic_write

PATH = Path.home() / ".vortis" / "habits.json"
MIN_COUNT = 3
SHOWN = 5
KEEP = 200
_lock = threading.Lock()


def part_of_day(hour: int) -> str:
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 22:
        return "evening"
    return "night"


def _load() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def record(action: str, now: float | None = None) -> None:
    action = " ".join(str(action or "").split())[:60]
    if not action:
        return
    t = time.localtime(now if now is not None else time.time())
    key = f"{action}|{part_of_day(t.tm_hour)}"
    with _lock:
        data = _load()
        entry = data.get(key) or {"count": 0}
        entry["count"] = int(entry.get("count", 0)) + 1
        entry["last"] = time.strftime("%Y-%m-%d", t)
        data[key] = entry
        if len(data) > KEEP:
            for k in sorted(data, key=lambda k: (data[k].get("count", 0), data[k].get("last", "")))[:len(data) - KEEP]:
                data.pop(k, None)
        try:
            PATH.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(PATH, json.dumps(data, ensure_ascii=False, indent=1))
        except Exception as e:
            print(f"[Habits] save: {e}")


def summary(limit: int = SHOWN) -> list[str]:
    with _lock:
        data = _load()
    ranked = sorted(((v.get("count", 0), k) for k, v in data.items() if v.get("count", 0) >= MIN_COUNT),
                    reverse=True)[:limit]
    out = []
    for count, key in ranked:
        action, _, when = key.partition("|")
        out.append(f"{action} in the {when} ({count}x)")
    return out


def now_hint(now: float | None = None) -> list[str]:
    when = part_of_day(time.localtime(now if now is not None else time.time()).tm_hour)
    return [s for s in summary(limit=20) if f" in the {when} " in s][:3]

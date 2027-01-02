"""Notifications held back while the user is away or focusing, delivered in one catch-up."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from core.files import atomic_write

STORE = Path.home() / ".vortis" / "held.json"
MAX_ITEMS = 50

_lock = threading.Lock()
_reasons: dict[str, float] = {}
_items: list[dict] | None = None
_path: Path = STORE


def use_store(path) -> None:
    global _path, _items
    with _lock:
        _path, _items = Path(path), None
        _reasons.clear()


def _load() -> list[dict]:
    global _items
    if _items is None:
        try:
            data = json.loads(_path.read_text(encoding="utf-8"))
            _items = [x for x in data if isinstance(x, dict) and x.get("text")] if isinstance(data, list) else []
        except Exception:
            _items = []
    return _items


def _save() -> None:
    try:
        _path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(_path, json.dumps(_items or [], ensure_ascii=False))
    except Exception:
        pass


def set_reason(reason: str, on: bool) -> None:
    with _lock:
        if on:
            _reasons.setdefault(reason, time.time())
        else:
            _reasons.pop(reason, None)


def reasons() -> list[str]:
    with _lock:
        return sorted(_reasons)


def since(reason: str) -> float | None:
    with _lock:
        return _reasons.get(reason)


def active() -> bool:
    with _lock:
        return bool(_reasons)


def add(text: str, source: str = "") -> None:
    text = " ".join(str(text or "").split())
    if not text:
        return
    with _lock:
        items = _load()
        items.append({"at": time.time(), "source": str(source or "")[:60], "text": text[:400]})
        del items[:-MAX_ITEMS]
        _save()


def pending() -> list[dict]:
    with _lock:
        return [dict(x) for x in _load()]


def drain() -> list[dict]:
    global _items
    with _lock:
        items = list(_load())
        _items = []
        _save()
        return items


def describe(items: list[dict]) -> str:
    lines = []
    for x in items:
        at = time.strftime("%H:%M", time.localtime(float(x.get("at") or 0)))
        src = f"{x['source']}: " if x.get("source") else ""
        lines.append(f"- {at} {src}{x['text']}")
    return "\n".join(lines)


def catch_up_prompt(items: list[dict], minutes: float, why: str = "away") -> str:
    gone = f"{int(minutes)} minutes" if minutes >= 1 else "a moment"
    head = (f"[CATCH-UP] The user is back after {gone} ({why}). Nobody asked just now. "
            "In English, in at most three short sentences, welcome them back")
    if not items:
        return head + ". Nothing came in while they were gone, so keep it to a few words."
    return (head + f" and tell them what came in ({len(items)} item"
            + ("s" if len(items) != 1 else "") + "), most important first:\n" + describe(items))

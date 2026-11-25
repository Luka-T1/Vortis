from __future__ import annotations

import json
import threading
import time
import uuid
from datetime import date, timedelta
from pathlib import Path

PATH = Path.home() / ".vortis" / "cards.json"
_lock = threading.Lock()


def _load(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(cards: list[dict], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cards, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def schedule(card: dict, quality: int, today: date | None = None) -> dict:
    q = max(0, min(5, int(quality)))
    today = today or date.today()
    reps, interval, ease = int(card.get("reps", 0)), int(card.get("interval", 0)), float(card.get("ease", 2.5))
    if q < 3:
        reps, interval = 0, 1
    else:
        reps += 1
        interval = 1 if reps == 1 else 6 if reps == 2 else max(1, round(interval * ease))
    ease = max(1.3, ease + 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
    out = dict(card)
    out.update(reps=reps, interval=interval, ease=round(ease, 3),
               due=(today + timedelta(days=interval)).isoformat(), last=today.isoformat())
    return out


def add(front: str, back: str, deck: str = "general", path: Path = PATH) -> dict:
    front, back = front.strip(), back.strip()
    if not front or not back:
        raise ValueError("a card needs a question and an answer")
    with _lock:
        cards = _load(path)
        for c in cards:
            if c["front"].lower() == front.lower() and c.get("deck") == deck:
                return c
        card = {"id": uuid.uuid4().hex[:8], "front": front, "back": back, "deck": deck.strip() or "general",
                "reps": 0, "interval": 0, "ease": 2.5, "due": date.today().isoformat(),
                "created": time.strftime("%Y-%m-%d")}
        cards.append(card)
        _save(cards, path)
        return card


def due(today: date | None = None, deck: str = "", path: Path = PATH) -> list[dict]:
    day = (today or date.today()).isoformat()
    cards = [c for c in _load(path) if c.get("due", day) <= day and (not deck or c.get("deck") == deck)]
    return sorted(cards, key=lambda c: (c.get("due", ""), c.get("ease", 2.5)))


def review(card_id: str, quality: int, today: date | None = None, path: Path = PATH) -> dict:
    with _lock:
        cards = _load(path)
        for i, c in enumerate(cards):
            if c["id"] == card_id:
                cards[i] = schedule(c, quality, today)
                _save(cards, path)
                return cards[i]
    raise KeyError(card_id)


def remove(card_id: str, path: Path = PATH) -> bool:
    with _lock:
        cards = _load(path)
        kept = [c for c in cards if c["id"] != card_id]
        if len(kept) == len(cards):
            return False
        _save(kept, path)
        return True


def stats(today: date | None = None, path: Path = PATH) -> dict:
    cards = _load(path)
    decks: dict[str, int] = {}
    for c in due(today, path=path):
        decks[c.get("deck", "general")] = decks.get(c.get("deck", "general"), 0) + 1
    return {"total": len(cards), "due": sum(decks.values()), "decks": decks}


def brief_line(today: date | None = None, path: Path = PATH) -> str:
    s = stats(today, path)
    if not s["due"]:
        return ""
    decks = ", ".join(f"{n} {d}" for d, n in sorted(s["decks"].items(), key=lambda x: -x[1]))
    return f"Study cards due today: {s['due']} ({decks})."

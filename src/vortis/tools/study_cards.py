"""Spaced-repetition study cards scheduled with SM-2."""

from __future__ import annotations

import json
import threading
import uuid
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional

from vortis.core.registry import ToolRegistry
from vortis.core.types import ToolResult
from vortis.tools._stubs import BaseTool, ToolSpec

_lock = threading.Lock()


def default_path() -> Path:
    from vortis.core.config import get_data_dir

    return get_data_dir() / "study_cards.json"


def _load(path: Path) -> List[Dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return data if isinstance(data, list) else []


def _save(cards: List[Dict[str, Any]], path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(cards, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(path)


def schedule(
    card: Dict[str, Any], quality: int, today: Optional[date] = None
) -> Dict[str, Any]:
    q = max(0, min(5, int(quality)))
    today = today or date.today()
    reps = int(card.get("reps", 0))
    interval = int(card.get("interval", 0))
    ease = float(card.get("ease", 2.5))
    if q < 3:
        reps, interval = 0, 1
    else:
        reps += 1
        if reps == 1:
            interval = 1
        elif reps == 2:
            interval = 6
        else:
            interval = max(1, round(interval * ease))
    ease = max(1.3, ease + 0.1 - (5 - q) * (0.08 + (5 - q) * 0.02))
    updated = dict(card)
    updated.update(
        reps=reps,
        interval=interval,
        ease=round(ease, 3),
        due=(today + timedelta(days=interval)).isoformat(),
        last=today.isoformat(),
    )
    return updated


class CardStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or default_path()

    def all(self) -> List[Dict[str, Any]]:
        return _load(self.path)

    def get(self, card_id: str) -> Optional[Dict[str, Any]]:
        return next((c for c in self.all() if c.get("id") == card_id), None)

    def add(self, front: str, back: str, deck: str = "general") -> Dict[str, Any]:
        front, back, deck = front.strip(), back.strip(), deck.strip() or "general"
        if not front or not back:
            raise ValueError("a card needs a question and an answer")
        with _lock:
            cards = _load(self.path)
            for card in cards:
                if card["front"].lower() == front.lower() and card.get("deck") == deck:
                    return card
            card = {
                "id": uuid.uuid4().hex[:8],
                "front": front,
                "back": back,
                "deck": deck,
                "reps": 0,
                "interval": 0,
                "ease": 2.5,
                "due": date.today().isoformat(),
                "created": date.today().isoformat(),
            }
            cards.append(card)
            _save(cards, self.path)
            return card

    def due(self, today: Optional[date] = None, deck: str = "") -> List[Dict[str, Any]]:
        day = (today or date.today()).isoformat()
        cards = [
            c
            for c in self.all()
            if c.get("due", day) <= day and (not deck or c.get("deck") == deck)
        ]
        return sorted(cards, key=lambda c: (c.get("due", ""), c.get("ease", 2.5)))

    def review(
        self, card_id: str, quality: int, today: Optional[date] = None
    ) -> Dict[str, Any]:
        with _lock:
            cards = _load(self.path)
            for i, card in enumerate(cards):
                if card.get("id") == card_id:
                    cards[i] = schedule(card, quality, today)
                    _save(cards, self.path)
                    return cards[i]
        raise KeyError(card_id)

    def remove(self, card_id: str) -> bool:
        with _lock:
            cards = _load(self.path)
            kept = [c for c in cards if c.get("id") != card_id]
            if len(kept) == len(cards):
                return False
            _save(kept, self.path)
            return True

    def stats(self, today: Optional[date] = None) -> Dict[str, Any]:
        decks: Dict[str, int] = {}
        for card in self.due(today):
            name = card.get("deck", "general")
            decks[name] = decks.get(name, 0) + 1
        return {"total": len(self.all()), "due": sum(decks.values()), "decks": decks}

    def brief_line(self, today: Optional[date] = None) -> str:
        s = self.stats(today)
        if not s["due"]:
            return ""
        decks = ", ".join(
            f"{n} {d}" for d, n in sorted(s["decks"].items(), key=lambda x: -x[1])
        )
        return f"Study cards due today: {s['due']} ({decks})."


_ACTIONS = ("add", "next", "reveal", "grade", "stats", "delete")


@ToolRegistry.register("study_cards")
class StudyCardsTool(BaseTool):
    """Spaced-repetition flash cards for revision sessions."""

    tool_id = "study_cards"

    def __init__(self, store: Optional[CardStore] = None) -> None:
        self._store = store
        self._current = ""

    @property
    def store(self) -> CardStore:
        if self._store is None:
            self._store = CardStore()
        return self._store

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="study_cards",
            description=(
                "Spaced-repetition study cards (SM-2). 'add' saves a question"
                " and answer in a deck; 'next' returns the next card due today,"
                " ask its question and wait for the user's answer; 'reveal'"
                " returns the correct answer so you can judge it; 'grade'"
                " records recall quality from 0 (no idea) to 5 (perfect) and"
                " schedules the next review; 'stats' counts due cards; 'delete'"
                " removes a card. Use for 'quiz me', 'make a card' or 'what"
                " should I revise today'."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(_ACTIONS)},
                    "question": {
                        "type": "string",
                        "description": "Card question, for add",
                    },
                    "answer": {"type": "string", "description": "Card answer, for add"},
                    "deck": {"type": "string", "description": "Deck or subject name"},
                    "card_id": {
                        "type": "string",
                        "description": "Card id from next, for reveal, grade or delete",
                    },
                    "quality": {
                        "type": "integer",
                        "minimum": 0,
                        "maximum": 5,
                        "description": "Recall quality, for grade",
                    },
                },
                "required": ["action"],
            },
            category="learning",
        )

    def _result(self, text: str, success: bool = True) -> ToolResult:
        return ToolResult(tool_name="study_cards", content=text, success=success)

    def execute(self, **params: Any) -> ToolResult:
        action = str(params.get("action") or "").strip().lower()
        deck = str(params.get("deck") or "").strip()
        card_id = str(params.get("card_id") or self._current).strip()
        store = self.store
        try:
            if action == "add":
                card = store.add(
                    str(params.get("question") or ""),
                    str(params.get("answer") or ""),
                    deck or "general",
                )
                return self._result(
                    f"Card {card['id']} saved in deck {card['deck']},"
                    " first review today."
                )
            if action == "next":
                cards = store.due(deck=deck)
                if not cards:
                    self._current = ""
                    return self._result(
                        "No cards are due. Everything is revised for today."
                    )
                card = cards[0]
                self._current = card["id"]
                return self._result(
                    f"Card {card['id']} ({card['deck']}, {len(cards)} due)."
                    f" Ask the user and wait for the answer: {card['front']}"
                )
            if action == "reveal":
                card = store.get(card_id) if card_id else None
                if card is None:
                    return self._result(
                        "No card is open. Use next first.", success=False
                    )
                return self._result(
                    f"Correct answer: {card['back']}. Compare it with the"
                    " user's answer, then grade it."
                )
            if action == "grade":
                if not card_id:
                    return self._result(
                        "No card is open. Use next first.", success=False
                    )
                if params.get("quality") is None:
                    return self._result(
                        "Grade needs a quality from 0 to 5.", success=False
                    )
                card = store.review(card_id, int(params["quality"]))
                self._current = ""
                left = len(store.due(deck=deck))
                return self._result(
                    f"Recorded. Next review on {card['due']}."
                    f" {left} card(s) still due today."
                )
            if action == "delete":
                if store.remove(card_id):
                    if card_id == self._current:
                        self._current = ""
                    return self._result("Card deleted.")
                return self._result("No such card.", success=False)
            if action == "stats":
                line = store.brief_line()
                return self._result(
                    line
                    or f"No cards due today. {store.stats()['total']} card(s) in total."
                )
        except KeyError:
            return self._result("No such card.", success=False)
        except ValueError as exc:
            return self._result(str(exc), success=False)
        return self._result(
            f"Unknown action. Use one of: {', '.join(_ACTIONS)}.", success=False
        )


__all__ = ["CardStore", "StudyCardsTool", "schedule"]

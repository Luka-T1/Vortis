PLUGIN = {
    "name": "study_cards",
    "description": (
        "Spaced-repetition study cards (SM-2). Actions: 'add' a card (question and answer, optional "
        "deck); 'next' gives the next card due today, read the question to the user and wait for "
        "their answer; 'reveal' gives the correct answer of that card so you can judge the user's "
        "answer; 'grade' records how well they knew it, quality 0 (no idea) to 5 (perfect), and "
        "schedules the next review; 'stats' says how many cards are due; 'delete' removes a card. "
        "Use it for 'quiz me', 'study', 'make a card', 'what do I need to revise today'."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "add, next, reveal, grade, stats or delete"},
            "question": {"type": "STRING", "description": "Card question, for add"},
            "answer": {"type": "STRING", "description": "Card answer, for add"},
            "deck": {"type": "STRING", "description": "Deck or subject name"},
            "card_id": {"type": "STRING", "description": "Card id from next, for reveal, grade or delete"},
            "quality": {"type": "INTEGER", "description": "0 to 5, for grade"},
        },
        "required": ["action"],
    },
}

_current = {"id": ""}


def _find(card_id: str):
    from core import srs

    return next((c for c in srs._load(srs.PATH) if c["id"] == card_id), None)


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import srs

    action = str(parameters.get("action") or "").strip().lower()
    deck = str(parameters.get("deck") or "").strip()
    card_id = str(parameters.get("card_id") or _current["id"]).strip()
    try:
        if action == "add":
            card = srs.add(str(parameters.get("question") or ""), str(parameters.get("answer") or ""),
                           deck or "general")
            return f"Card saved in deck {card['deck']}, first review today."
        if action == "next":
            cards = srs.due(deck=deck)
            if not cards:
                _current["id"] = ""
                return "No cards are due. Everything is revised for today."
            card = cards[0]
            _current["id"] = card["id"]
            return (f"Card {card['id']} ({card['deck']}, {len(cards)} due). Ask the user this question "
                    f"and wait for the answer: {card['front']}")
        if action == "reveal":
            card = _find(card_id)
            if not card:
                return "There is no card open. Use next first."
            return f"Correct answer: {card['back']}. Compare it with the user's answer, tell them, then grade it."
        if action == "grade":
            card = srs.review(card_id, int(parameters.get("quality") or 0))
            _current["id"] = ""
            left = len(srs.due(deck=deck))
            return f"Recorded. Next review on {card['due']}. {left} card(s) still due today."
        if action == "delete":
            return "Card deleted." if srs.remove(card_id) else "No such card."
        if action == "stats":
            s = srs.stats()
            return srs.brief_line() or f"No cards due today. {s['total']} card(s) in total."
    except KeyError:
        return "No such card."
    except Exception as e:
        return f"Study cards failed: {e}"
    return "Unknown action. Use add, next, reveal, grade, stats or delete."

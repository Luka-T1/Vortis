from datetime import date

from core import srs


def test_sm2_intervals_grow_and_reset():
    day = date(2026, 11, 25)
    card = {"reps": 0, "interval": 0, "ease": 2.5}
    card = srs.schedule(card, 5, day)
    assert card["interval"] == 1 and card["due"] == "2026-11-26"
    card = srs.schedule(card, 4, day)
    assert card["interval"] == 6
    card = srs.schedule(card, 4, day)
    assert card["interval"] == round(6 * card["ease"]) or card["interval"] >= 14
    failed = srs.schedule(card, 1, day)
    assert failed["reps"] == 0 and failed["interval"] == 1
    assert failed["ease"] >= 1.3


def test_ease_never_below_floor():
    card = {"reps": 3, "interval": 10, "ease": 1.3}
    for _ in range(5):
        card = srs.schedule(card, 0)
    assert card["ease"] == 1.3


def test_add_due_review_cycle(tmp_path):
    path = tmp_path / "cards.json"
    card = srs.add("Downforce formula?", "F = 0.5 rho v^2 S Cl", "aero", path)
    assert srs.add("downforce formula?", "dup", "aero", path)["id"] == card["id"]
    assert [c["id"] for c in srs.due(path=path)] == [card["id"]]
    srs.review(card["id"], 5, path=path)
    assert srs.due(path=path) == []
    assert srs.stats(path=path) == {"total": 1, "due": 0, "decks": {}}
    assert srs.brief_line(path=path) == ""
    assert srs.remove(card["id"], path) and not srs.remove(card["id"], path)


def test_brief_line_counts_decks(tmp_path):
    path = tmp_path / "cards.json"
    srs.add("a", "1", "math", path)
    srs.add("b", "2", "math", path)
    srs.add("c", "3", "aero", path)
    assert srs.brief_line(path=path) == "Study cards due today: 3 (2 math, 1 aero)."

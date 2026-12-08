from __future__ import annotations

from datetime import date

import pytest

from vortis.tools.study_cards import CardStore, StudyCardsTool, schedule


@pytest.fixture
def store(tmp_path):
    return CardStore(tmp_path / "cards.json")


@pytest.fixture
def tool(store):
    return StudyCardsTool(store=store)


def test_first_good_answers_follow_sm2_intervals():
    card = {"reps": 0, "interval": 0, "ease": 2.5}
    day = date(2026, 1, 1)
    first = schedule(card, 5, day)
    second = schedule(first, 5, day)
    third = schedule(second, 5, day)
    assert (first["interval"], second["interval"]) == (1, 6)
    assert third["interval"] == round(6 * second["ease"])
    assert first["due"] == "2026-01-02"


def test_failed_recall_resets_and_lowers_ease():
    card = {"reps": 4, "interval": 20, "ease": 2.5}
    out = schedule(card, 1, date(2026, 1, 1))
    assert out["reps"] == 0
    assert out["interval"] == 1
    assert out["ease"] < 2.5


def test_ease_never_drops_below_floor():
    card = {"reps": 0, "interval": 0, "ease": 1.3}
    assert schedule(card, 0)["ease"] == 1.3


def test_duplicate_question_in_same_deck_is_not_added_twice(store):
    a = store.add("Capital of France?", "Paris", "geo")
    b = store.add("capital of france?", "Paris", "geo")
    assert a["id"] == b["id"]
    assert len(store.all()) == 1


def test_due_and_stats(store):
    store.add("Q1", "A1", "math")
    store.add("Q2", "A2", "physics")
    assert store.stats()["due"] == 2
    assert len(store.due(deck="math")) == 1
    assert "Study cards due today: 2" in store.brief_line()


def test_tool_runs_a_full_review(tool, store):
    assert tool.execute(action="add", question="2+2?", answer="4", deck="math").success
    nxt = tool.execute(action="next")
    assert "2+2?" in nxt.content
    assert "4" in tool.execute(action="reveal").content
    graded = tool.execute(action="grade", quality=5)
    assert graded.success
    assert store.due() == []
    assert "No cards are due" in tool.execute(action="next").content


def test_grade_requires_open_card_and_quality(tool):
    assert not tool.execute(action="grade", quality=4).success
    tool.execute(action="add", question="Q", answer="A")
    tool.execute(action="next")
    assert not tool.execute(action="grade").success


def test_add_needs_question_and_answer(tool):
    assert not tool.execute(action="add", question="Only question").success


def test_unknown_action(tool):
    assert not tool.execute(action="dance").success


def test_corrupt_file_reads_as_empty(tmp_path):
    path = tmp_path / "cards.json"
    path.write_text("{not json", encoding="utf-8")
    assert CardStore(path).all() == []

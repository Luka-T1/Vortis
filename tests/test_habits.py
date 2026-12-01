import time

from core import habits


def test_habit_shows_after_repeats(tmp_path, monkeypatch):
    monkeypatch.setattr(habits, "PATH", tmp_path / "h.json")
    morning = time.mktime((2026, 12, 1, 9, 0, 0, 0, 0, -1))
    for _ in range(3):
        habits.record("open_app excel", morning)
    habits.record("open_app paint", morning)
    assert habits.summary() == ["open_app excel in the morning (3x)"]
    assert habits.now_hint(morning) == ["open_app excel in the morning (3x)"]


def test_memory_prompt_lists_habits(tmp_path, monkeypatch):
    from memory import memory_manager

    monkeypatch.setattr(habits, "PATH", tmp_path / "h.json")
    for _ in range(3):
        habits.record("menu EXCEL OPEN")
    text = memory_manager.format_memory_for_prompt({"identity": {}})
    assert "[HABITS" in text and "menu EXCEL OPEN" in text

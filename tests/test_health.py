import pytest

from core import health


def test_water_and_meals_add_up(tmp_path):
    p = tmp_path / "h.json"
    assert health.add_water(250, "2026-11-25", p) == 250
    assert health.add_water(500, "2026-11-25", p) == 750
    assert health.add_meal("burek", 700, "2026-11-25", p) == 700
    assert health.add_meal("salad", 150, "2026-11-25", p) == 850
    s = health.summary("2026-11-25", p)
    assert s["kcal_left"] == 2300 - 850 and len(s["meals"]) == 2
    assert health.undo_meal("2026-11-25", p) == "salad"
    assert health.spoken("2026-11-25", p) == "Water 0.8 of 2.5 litres; 700 of 2300 kcal from 1 meal(s)."


def test_rejects_nonsense(tmp_path):
    p = tmp_path / "h.json"
    with pytest.raises(ValueError):
        health.add_water(0, path=p)
    with pytest.raises(ValueError):
        health.add_meal("", 100, path=p)
    with pytest.raises(ValueError):
        health.set_goal("steps", 10, p)


def test_goals_and_fridge(tmp_path):
    p = tmp_path / "h.json"
    health.set_goal("kcal_goal", 2000, p)
    assert health.summary("2026-01-01", p)["kcal_goal"] == 2000
    assert health.set_fridge(["eggs", "cheese"], path=p) == ["eggs", "cheese"]
    assert health.set_fridge(["Eggs", "ham"], "add", p) == ["eggs", "cheese", "ham"]
    assert health.set_fridge(["cheese"], "remove", p) == ["eggs", "ham"]
    assert "eggs, ham" in health.dinner_prompt(health.fridge(p), 900)


def test_brief_uses_last_past_day(tmp_path):
    p = tmp_path / "h.json"
    assert health.brief_line(p) == ""
    health.add_water(1000, "2020-01-02", p)
    assert health.brief_line(p).startswith("Yesterday: water 1000 ml")

import json

import pytest

from core import study
from plugins import study as plugin

LESSON = {
    "title": "Pamćenje",
    "steps": [
        {"title": "Tok informacija", "text": "Informacija ide od čula do memorije.", "say": "Krenimo od toka.",
         "check": "Šta je prvo?", "visual": {"kind": "diagram", "title": "Tok",
                                             "nodes": ["Čula", "Kratkoročna", "Dugoročna"],
                                             "edges": [["Čula", "Kratkoročna"], ["Kratkoročna", "Dugoročna", "ponavljanje"]]}},
        {"title": "Izohipse", "text": "Krive istog nivoa.", "say": "Pogledaj krive.", "check": "Gde je vrh?",
         "visual": {"kind": "function", "expressions": "x^2 + y^2", "x_from": -3, "x_to": 3}},
        {"title": "Bez slike", "text": "Rezime.", "say": "Rezime.", "check": "", "visual": {"kind": "none"}},
    ],
}


class Player:
    def __init__(self):
        self.images, self.panels = [], []

    def show_image(self, path, title=""):
        self.images.append(path)

    def show_content(self, title, text):
        self.panels.append((title, text))

    def write_log(self, text):
        pass


@pytest.fixture(autouse=True)
def _reset():
    study.end()
    yield
    study.end()


def test_lesson_is_parsed_and_each_visual_is_drawn():
    lesson = study.make("pamćenje", ask=lambda s, p: json.dumps(LESSON))
    assert [s["title"] for s in lesson["steps"]] == ["Tok informacija", "Izohipse", "Bez slike"]
    study.set_lesson(lesson)
    p = Player()
    out = study.show(p)
    assert out.startswith("Step 1 of 3") and p.images[-1].endswith(".gif")
    assert "Šta je prvo?" in p.panels[-1][1]
    assert plugin.run({"action": "next"}, p).startswith("Step 2 of 3")
    assert p.images[-1].endswith(".png")
    plugin.run({"action": "next"}, p)
    assert len(p.images) == 2
    assert "recap" in plugin.run({"action": "next"}, p)
    assert plugin.run({"action": "back"}, p).startswith("Step 2 of 3")


def test_a_broken_visual_does_not_stop_the_lesson():
    bad = {"title": "x", "steps": [{"title": "a", "text": "b", "say": "", "check": "",
                                    "visual": {"kind": "function", "expressions": "x +* 2"}}]}
    study.set_lesson(study.make("x", ask=lambda s, p: json.dumps(bad)))
    p = Player()
    assert "could not be drawn" in study.show(p)
    assert p.panels and not p.images


def test_garbage_from_the_model_is_an_error():
    with pytest.raises(ValueError):
        study.make("x", ask=lambda s, p: "no lesson here")
    assert plugin.run({"action": "next"}).startswith("No lesson is open")

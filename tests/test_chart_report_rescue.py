import json

import pytest

from core import models, specialists

CHART = {"type": "bar", "title": "Snaga", "series": [{"name": "kW", "x": ["a", "b"], "y": [1, 2]}]}
ANSWER = "Motor B je jači.\n---\nDetalji\n```chart\n" + json.dumps(CHART) + "\n```"
QUESTION = "Koji motor ima veću snagu?"


class Claude:
    label = ""

    def __init__(self):
        self.calls = []

    def complete(self, messages, tools=None, **kw):
        self.calls.append(kw)
        return ANSWER, []


class Player:
    def __init__(self):
        self.content, self.images, self.said, self.logs = [], [], [], []

    def show_content(self, title, text):
        self.content.append((title, text))

    def show_image(self, path, title):
        self.images.append((path, title))

    def request_say(self, text):
        self.said.append(text)

    def write_log(self, text):
        self.logs.append(text)


@pytest.fixture
def down(monkeypatch):
    """Every cheap model fails, Gemini with a 503."""
    state = {"cfg": dict(models.DEFAULTS), "claude_ready": True, "seen": [], "claude": Claude(), "answers": {}}
    real = models.Cascade._ask

    def ask(self, rung, *a, **k):
        state["seen"].append(rung)
        if rung == "claude":
            return real(self, rung, *a, **k)
        if rung in state["answers"]:
            return {"text": state["answers"][rung], "calls": []}
        raise RuntimeError("503 UNAVAILABLE" if rung == "gemini" else "connection refused")

    monkeypatch.setattr(models, "settings", lambda: state["cfg"])
    monkeypatch.setattr(models, "configured", lambda r, cfg=None, probe=True:
                        state["claude_ready"] if r == "claude" else r in ("gemini", "deepseek", "ollama"))
    monkeypatch.setattr(models.Cascade, "_ask", ask)
    monkeypatch.setattr(models.Cascade, "claude", lambda self: state["claude"])
    models.reset_cooling()
    yield state
    models.reset_cooling()


@pytest.fixture
def deep_think(monkeypatch):
    from core import charts
    from plugins import deep_think

    monkeypatch.setattr(deep_think, "_system", lambda: "system")
    monkeypatch.setattr(charts, "render", lambda spec, path=None: "chart.png")
    return deep_think


def test_analysis_with_a_chart_survives_a_gemini_503(down, deep_think):
    player = Player()
    deep_think._work(QUESTION, "", "normal", player)
    assert down["seen"][0] == "gemini" and down["seen"][-1] == "claude"
    assert "```chart" in player.content[0][1] and not player.images
    assert "Motor B je jači." in player.said[0]
    assert down["claude"].calls[0]["model"] == "sonnet"


def test_claude_is_not_touched_while_a_cheaper_model_answers(down, deep_think):
    down["answers"]["deepseek"] = ANSWER
    player = Player()
    deep_think._work(QUESTION, "", "normal", player)
    assert down["seen"] == ["gemini", "deepseek"] and "```chart" in player.content[0][1]
    assert not down["claude"].calls


@pytest.mark.parametrize("blocked", ["never", "budget"])
def test_the_claude_switch_and_daily_budget_still_hold(down, deep_think, blocked):
    if blocked == "never":
        down["cfg"]["claude"] = "never"
    else:
        down["claude_ready"] = False
    player = Player()
    deep_think._work(QUESTION, "", "normal", player)
    assert not down["claude"].calls and not player.content
    assert "could not be finished" in player.said[0]


def test_specialist_survives_a_gemini_503(down):
    spec = specialists.parse("---\nname: aero\ntitle: Aero\ndescription: drag\n---\nYou do aero.")
    desk = specialists.Desk({"aero": spec}, offline=lambda s, q: "", profile=lambda: "")
    text, online = desk.ask("aero", QUESTION, log=lambda *_: None)
    assert online and text == ANSWER and down["seen"][-1] == "claude"


def test_other_callers_still_keep_claude_for_hard_work(down):
    with pytest.raises(models.NoModel):
        models.Cascade(log=lambda *_: None).turn("", [{"role": "user", "text": QUESTION}])
    assert not down["claude"].calls

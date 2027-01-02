import pytest

from core import gemini, models, session_rules, specialists
from core.router import Router

LIMIT = "You've hit your weekly limit · resets Jan 4, 12pm"


@pytest.fixture(autouse=True)
def rested():
    models.reset_cooling()
    yield
    models.reset_cooling()


def script(monkeypatch, replies):
    asked = []
    monkeypatch.setattr(gemini, "text", lambda prompt, **kw: asked.append(prompt) or replies.pop(0))
    return asked


def test_the_reserve_model_computes_before_it_answers(monkeypatch):
    asked = script(monkeypatch, ["```python\nprint(6*7)\n```", "It is 42.\n---\n$$6\\cdot 7=42$$"])
    text, computed = specialists._offline("system", "six times seven?")
    assert computed and text.startswith("It is 42.") and "\n42\n" in asked[1]


def test_broken_code_twice_never_becomes_a_number(monkeypatch):
    bad = "```python\nprint(1/0)\n```"
    asked = script(monkeypatch, [bad, bad, "Use the formula."])
    assert specialists._offline("system", "q") == ("Use the formula.", False)
    assert "ZeroDivisionError" in asked[1] and "no number was" in asked[2]


@pytest.mark.parametrize("serbian, mark", [(True, "rezervni model"), (False, "reserve model")])
def test_only_unchecked_answers_carry_the_mark(monkeypatch, serbian, mark):
    monkeypatch.setattr(session_rules, "is_serbian", lambda lang=None: serbian)
    spec = specialists.parse("---\nname: aero\ntitle: Aero\ndescription: drag\n---\nYou do aero.")

    def ask(got):
        def broken():
            raise RuntimeError("down")
        return specialists.Desk({"aero": spec}, factory=broken, offline=lambda s, q: got,
                                profile=lambda: "").ask("aero", "q", log=lambda *_: None)[0]
    assert ask(("3 kPa", True)) == "3 kPa"
    assert mark in ask(("3 kPa", False))


@pytest.mark.parametrize("question, shown", [
    ("Koliki je moment kod uklještenja grede?", False), ("linearno programiranje, minimum?", False),
    ("Napiši mi kod za sortiranje", True), ("python function for drag", True)])
def test_code_is_shown_only_when_asked_for(question, shown):
    got = []

    class Player:
        def show_content(self, title, text):
            got.append(text)

        def request_say(self, text):
            got.append(text)

    specialists.present(Player(), "T", question, "Two.\n---\n$$x=2$$\n```python\nprint(2)\n```\nEnd")
    assert ("print(2)" in got[0]) is shown and "$$x=2$$" in got[0]


def test_claude_rests_after_its_limit_and_others_answer(monkeypatch):
    calls = []

    class Claude:
        label = ""

        def complete(self, *a, **k):
            calls.append(1)
            raise RuntimeError(LIMIT)

    monkeypatch.setattr(models, "configured", lambda r, cfg=None, probe=True: r in ("gemini", "claude"))
    monkeypatch.setattr(models, "settings", lambda: dict(models.DEFAULTS))
    monkeypatch.setattr(models.Cascade, "_ask", lambda self, *a, **k: {"text": "fine", "calls": []})
    router = Router("t", claude=Claude, log=lambda *_: None, rescue=True)
    for _ in range(2):
        assert router.complete([{"role": "user", "content": "q"}], model="opus")[0] == "fine"
    assert len(calls) == 1 and models.cooling("claude")


def test_gemini_gets_a_short_budget_only_when_another_model_waits(monkeypatch):
    seen = []
    ready = {"gemini", "deepseek"}
    monkeypatch.setattr(models, "configured", lambda r, cfg=None, probe=True: r in ready)
    monkeypatch.setattr(models, "settings", lambda: dict(models.DEFAULTS))

    def ask(self, rung, *a, budget=None, **k):
        seen.append((rung, budget))
        return {"text": "ok", "calls": []}

    monkeypatch.setattr(models.Cascade, "_ask", ask)
    cascade = models.Cascade(rescue=True, log=lambda *_: None)
    cascade.turn("", [{"role": "user", "text": "q"}])
    ready.discard("deepseek")
    cascade.turn("", [{"role": "user", "text": "q"}])
    assert seen == [("gemini", models.PATIENCE), ("gemini", None)]


def test_values_computed_before_an_outage_are_kept():
    from providers.base import FunctionCall

    class Llm:
        def complete(self, messages, tools=None, **kw):
            if messages[-1]["role"] == "tool":
                raise RuntimeError("503")
            return "", [FunctionCall(id="1", name="python", args={"code": "print('q =', 2940)"})]

    spec = specialists.parse("---\nname: aero\ntitle: Aero\ndescription: drag\n---\nYou do aero.")
    asked = []
    desk = specialists.Desk({"aero": spec}, factory=Llm, profile=lambda: "",
                            offline=lambda s, q: asked.append(q) or "It is 2940 Pa.")
    text, _ = desk.ask("aero", "pressure?", log=lambda *_: None)
    assert text == "It is 2940 Pa." and "q = 2940" in asked[0]

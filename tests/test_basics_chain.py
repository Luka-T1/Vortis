import time

import pytest

from core import gemini, lifecycle, models
from core.operate import agent
from core.tasks import brain

LADDER = ["a", "b"]


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.setattr(gemini, "_cooling", lambda m: m in RESTING)
    monkeypatch.setattr(gemini, "api_key", lambda refresh=False: "k")
    monkeypatch.setattr(gemini, "_provider_rungs", lambda smart: [])
    RESTING.clear()


RESTING: set = set()


def test_a_daily_quota_rests_until_it_is_renewed_and_a_short_one_for_the_time_it_names():
    daily = gemini.quota_rest("429 RESOURCE_EXHAUSTED quotaId GenerateRequestsPerDayPerProjectPerModel retryDelay: '12s'")
    assert daily == pytest.approx(min(gemini._seconds_to_reset(), gemini._GONE_SECONDS - 1.0), abs=5)
    assert gemini.quota_rest("429 please retry in 900.5s") == 900.5
    assert gemini.quota_rest("429 please retry in 3s") == gemini._COOLDOWN_SECONDS


def test_exhausted_models_are_not_called_again_when_there_is_another_way(monkeypatch):
    asked = []
    monkeypatch.setattr(brain, "_ask_gemini", lambda model, *a, **k: asked.append(model))
    monkeypatch.setattr(gemini, "all_resting", lambda ladder: True)
    with pytest.raises(brain.NoModel):
        brain.ask("s", [], None, providers=False, alone=False)
    assert asked == []


def test_all_resting_needs_every_model():
    RESTING.add("a")
    assert not gemini.all_resting(LADDER)
    RESTING.add("b")
    assert gemini.all_resting(LADDER) and not gemini.all_resting([])


def test_one_answer_never_walks_longer_than_its_budget(monkeypatch):
    clock = [100.0]
    waits = []
    monkeypatch.setattr(brain.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(gemini, "usable_rungs", lambda ladder: ["m1", "m2", "m3", "m4"])
    monkeypatch.setattr(gemini, "all_resting", lambda ladder: False)
    monkeypatch.setattr(gemini, "_cool", lambda *a, **k: None)

    def slow(model, system, turns, decls, timeout_ms=40_000):
        waits.append(timeout_ms / 1000)
        clock[0] += timeout_ms / 1000
        raise RuntimeError("504 DEADLINE_EXCEEDED")

    monkeypatch.setattr(brain, "_ask_gemini", slow)
    with pytest.raises(brain.NoModel):
        brain.ask("s", [], None, providers=False, alone=False, budget=9.0)
    assert clock[0] - 100.0 <= 9.0 and waits


def test_the_cascade_gives_every_model_only_the_time_that_is_left(monkeypatch):
    clock, given = [0.0], []
    monkeypatch.setattr(models.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(models, "ladder", lambda level, cfg: ["gemini", "deepseek", "ollama"])
    monkeypatch.setattr(models, "cooling", lambda r: False)
    monkeypatch.setattr(models, "cool", lambda *a, **k: None)
    monkeypatch.setattr(models, "model_of", lambda rung, level, cfg: rung)
    cascade = models.Cascade(label="t")

    def ask(rung, system, turns, decls, level, cfg, timeout, temperature, claude, budget=None):
        given.append((rung, timeout))
        clock[0] += timeout
        raise RuntimeError("504 timeout")

    monkeypatch.setattr(cascade, "_ask", ask)
    with pytest.raises(models.NoModel):
        cascade.turn("s", [{"role": "user", "text": "x"}], None, budget=12.0, cheap_only=True)
    assert clock[0] <= 12.0 and given[0][1] <= 12.0


def test_the_operator_has_an_end(monkeypatch):
    assert agent.BUDGET_S <= 300 and agent.TURN_S < agent.BUDGET_S and agent.time is time


def test_a_failed_task_is_told_in_plain_words():
    reg = lifecycle.registry()
    job = reg.new("operate", request="x")
    job.error = "gemini-3.8-flash: 504 DEADLINE_EXCEEDED. Deadline expired"
    note = lifecycle._failed_note(job)
    assert "504" not in note and "DEADLINE" not in note and "gemini" not in note


def test_a_quota_error_in_a_direct_call_moves_on_to_the_next_model(monkeypatch):
    from types import SimpleNamespace

    asked, rested = [], []

    def generate_content(model, **kw):
        asked.append(model)
        if len(asked) == 1:
            raise RuntimeError("429 RESOURCE_EXHAUSTED retry in 700s")
        return SimpleNamespace(text="dobro")

    monkeypatch.setattr(gemini, "_LADDERS", {"t": ("m1", "m2"), gemini.SMART: ("m1", "m2")})
    monkeypatch.setattr(gemini, "usable_rungs", list)
    monkeypatch.setattr(gemini, "_cool", lambda model, seconds=0: rested.append((model, seconds)))
    monkeypatch.setattr(gemini, "client", lambda **k: SimpleNamespace(models=SimpleNamespace(generate_content=generate_content)))
    reply = gemini.call("x", tier="t")
    assert asked == ["m1", "m2"] and reply.text == "dobro" and rested == [("m1", 700.0)]

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import gemini
from core.tasks import brain

RUNGS = ["gemini-3.5-flash", "gemini-3.8-flash", "gemini-3.6-flash", "gemini-flash-latest", "gemini-3.7-flash"]
QUOTA = "429 RESOURCE_EXHAUSTED. You exceeded your current quota"
DEADLINE = "504 DEADLINE_EXCEEDED. Deadline expired before operation could complete."


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def walk(monkeypatch, outcomes, budget=True):
    clock = Clock()
    seen = []
    monkeypatch.setattr(brain.time, "monotonic", clock)
    monkeypatch.setattr(gemini, "api_key", lambda refresh=False: "k")
    monkeypatch.setattr(gemini, "usable_rungs", lambda ladder: list(RUNGS))
    monkeypatch.setattr(gemini, "_provider_rungs", lambda smart: [])
    monkeypatch.setattr(gemini, "_cool", lambda *a, **k: None)
    if not budget:
        monkeypatch.setattr(brain, "SLOW_RUNG_S", 40.0)
        monkeypatch.setattr(brain, "WALK_BUDGET_S", 1e9)

    def fake(model, system, turns, decls, timeout_ms=40_000):
        err, cost = outcomes[model]
        clock.t += min(cost, timeout_ms / 1000.0)
        seen.append((model, timeout_ms))
        raise RuntimeError(err)

    monkeypatch.setattr(brain, "_ask_gemini", fake)
    with pytest.raises(brain.NoModel):
        brain.ask("s", [], None, providers=False, alone=False)
    return clock.t - 1000.0, seen


OUTCOMES = {
    "gemini-3.5-flash": (QUOTA, 0.25),
    "gemini-3.8-flash": (DEADLINE, 38.8),
    "gemini-3.6-flash": (QUOTA, 0.28),
    "gemini-flash-latest": (DEADLINE, 38.8),
    "gemini-3.7-flash": (DEADLINE, 38.8),
}


def test_walk_before_budget_is_serial_timeouts(monkeypatch):
    total, _ = walk(monkeypatch, OUTCOMES, budget=False)
    assert total > 115


def test_walk_with_budget_is_bounded(monkeypatch):
    total, seen = walk(monkeypatch, OUTCOMES)
    assert total < 50
    assert seen[0][1] == 40_000
    assert all(ms <= 8_000 for _, ms in seen[2:])

import time

import pytest

from core.tasks import brain


def models(monkeypatch, strong, quick):
    def ask(system, turns, decls, want=None, budget=None, **kw):
        kind = quick if want("gemini-3.5-flash-lite") else strong
        time.sleep(kind[0])
        if isinstance(kind[1], Exception):
            raise kind[1]
        return {"text": kind[1], "calls": []}
    monkeypatch.setattr(brain, "ask", ask)


@pytest.mark.parametrize("strong, quick, winner", [
    ((0.01, "strong"), (0.01, "quick"), "strong"),
    ((1.0, "strong"), (0.01, "quick"), "quick"),
    ((0.01, RuntimeError("503")), (0.01, "quick"), "quick"),
    ((0.4, "strong"), (0.01, RuntimeError("503")), "strong"),
])
def test_first_good_answer_wins(monkeypatch, strong, quick, winner):
    models(monkeypatch, strong, quick)
    began = time.monotonic()
    assert brain.race("", [], None, budget=3, head_start=0.15)["text"] == winner
    assert time.monotonic() - began < 0.9


def test_both_failing_or_hanging_ends_in_time(monkeypatch):
    models(monkeypatch, (0, RuntimeError("one")), (0, RuntimeError("two")))
    with pytest.raises(brain.NoModel, match="one; two"):
        brain.race("", [], None, budget=3, head_start=0.1)
    models(monkeypatch, (9, "late"), (9, "late"))
    began = time.monotonic()
    with pytest.raises(brain.NoModel):
        brain.race("", [], None, budget=0.3, head_start=0.1)
    assert time.monotonic() - began < 2

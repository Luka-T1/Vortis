from __future__ import annotations

from core.formula import limits as limitlib
from core.formula.calc_base import NOT_RELIABLE, Calc, Result
from core.formula.calc_chassis import DAMPERS, SPRINGS
from core.formula.calc_roll import ROLL, TRANSFER
from core.formula.calc_steer import ACKERMANN, GEOMETRY, RACK, SETTINGS, SKIDPAD, WHEEL
from core.formula import voice

REGISTRY: dict[str, Calc] = {c.id: c for c in (SPRINGS, DAMPERS, ROLL, TRANSFER, ACKERMANN, RACK, WHEEL, GEOMETRY, SETTINGS, SKIDPAD)}
def topic_of(text: str) -> str:
    return voice.topic_of(text)


def run(calc_id: str, setup: dict, overrides: dict | None = None, home=None) -> Result:
    return REGISTRY[calc_id].run(setup, overrides, limitlib.load(home))


def run_all(setup: dict, home=None) -> list[Result]:
    lim = limitlib.load(home)
    return [c.run(setup, None, lim) for c in REGISTRY.values()]


def failed_limits(setup: dict, home=None) -> list[str]:
    return [f"{r.title}: {f}" for r in run_all(setup, home) for f in r.findings]


__all__ = ["REGISTRY", "NOT_RELIABLE", "run", "run_all", "failed_limits", "topic_of"]

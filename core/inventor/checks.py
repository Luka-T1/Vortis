"""Requested versus measured: every modelling step ends in a Check record."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional, Sequence

TOL_MM = 0.01
TOL_DEG = 0.01


class CheckFailed(Exception):
    """Raised inside a transaction so Inventor undoes the step."""

    def __init__(self, checks: list):
        super().__init__("; ".join(c.text() for c in checks))
        self.checks = checks


@dataclass
class Check:
    step: str
    requested: Any
    measured: Any
    error: Optional[float]
    ok: bool
    tol: float = TOL_MM
    unit: str = "mm"
    note: str = ""

    def as_dict(self) -> dict:
        return {"step": self.step, "requested": self.requested, "measured": self.measured,
                "error": self.error, "ok": self.ok, "tol": self.tol, "unit": self.unit, "note": self.note}

    def text(self) -> str:
        if self.error is None:
            return f"{self.step}: {'ok' if self.ok else 'FAILED'} {self.note}".strip()
        return (f"{self.step}: requested {_fmt(self.requested)} {self.unit}, measured {_fmt(self.measured)} "
                f"{self.unit}, error {self.error:.6f} -> {'ok' if self.ok else 'FAILED'}")


def _fmt(v) -> str:
    if isinstance(v, (list, tuple)):
        return "[" + ", ".join(_fmt(x) for x in v) + "]"
    if isinstance(v, float):
        return f"{v:.6g}"
    return str(v)


def _err(requested, measured) -> float:
    if isinstance(requested, (list, tuple)):
        if not isinstance(measured, (list, tuple)) or len(measured) != len(requested):
            return float("inf")
        return max((_err(a, b) for a, b in zip(requested, measured)), default=0.0)
    if measured is None or requested is None:
        return float("inf")
    return abs(float(measured) - float(requested))


def compare(step: str, requested, measured, tol: float = TOL_MM, unit: str = "mm", note: str = "") -> Check:
    err = _err(requested, measured)
    return Check(step, requested, measured, err, err <= tol + 1e-12, tol, unit, note)


def flag(step: str, ok: bool, note: str = "") -> Check:
    return Check(step, None, None, None, bool(ok), 0.0, "", note)


@dataclass
class Report:
    checks: list = field(default_factory=list)

    def add(self, check: Check) -> Check:
        self.checks.append(check)
        return check

    def compare(self, *args, **kw) -> Check:
        return self.add(compare(*args, **kw))

    @property
    def ok(self) -> bool:
        return all(c.ok for c in self.checks)

    def failed(self) -> list:
        return [c for c in self.checks if not c.ok]

    def require(self) -> None:
        bad = self.failed()
        if bad:
            raise CheckFailed(bad)

    def as_list(self) -> list:
        return [c.as_dict() for c in self.checks]

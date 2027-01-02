from __future__ import annotations

import copy
import math
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Callable

from core.formula import limits as limitlib, setup as setups
from core.formula.kinematics import GeometryError
from core.formula.setup import SetupError

NOT_RELIABLE = "rezultat nije pouzdan"
RANGE_SRC = "iskustveni opseg"
ORIGINS = ("uneto", "iz setupa", "pretpostavka")
CAUGHT = (ValueError, ArithmeticError, GeometryError, SetupError)


@dataclass(frozen=True)
class I:
    key: str
    name: str
    unit: str
    lo: float
    hi: float
    typ: tuple | None = None
    ask: bool = True
    optional: bool = False
    path: tuple | None = None
    change: tuple | None = None
    derived: bool = False
    info: str = ""
    typ_src: str = RANGE_SRC


@dataclass(frozen=True)
class O:
    key: str
    name: str
    unit: str
    typ: tuple | None = None
    typ_src: str = RANGE_SRC
    sane: tuple = (-1e12, 1e12)
    digits: int = 4
    limit: str = ""
    card: bool = True


@dataclass
class Val:
    key: str
    name: str
    unit: str
    value: float | None
    origin: str
    typ: tuple | None = None
    typ_src: str = ""


@dataclass
class Out:
    key: str
    name: str
    unit: str
    value: float
    range_text: str
    status: str
    digits: int = 4
    card: bool = True


@dataclass
class Result:
    id: str
    title: str
    formula: str
    reference: str
    explanation: dict
    inputs: list
    outputs: list
    reliable: bool
    reasons: list
    checks: list
    warnings: list = field(default_factory=list)
    findings: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    said: str = ""
    raw: dict = field(default_factory=dict)

    def value(self, key: str) -> float | None:
        return next((o.value for o in self.outputs if o.key == key), None)

    def banner(self) -> str:
        return "Rezultat nije pouzdan: " + "; ".join(self.reasons) + "." if not self.reliable else ""

    def summary(self) -> str:
        parts = [self.banner(), self.said, *self.notes[:1]]
        if self.findings:
            parts.append("Granica nije ispunjena: " + "; ".join(self.findings))
        return " ".join(p for p in parts if p)

    def cards(self) -> list:
        tag = "" if self.reliable else " (nije pouzdan)"
        head = [("Samoprovera", "prošla", f"{sum(1 for _, ok in self.checks if ok)} provera")] if self.reliable else \
               [("Rezultat nije pouzdan", self.reasons[0][:70] if self.reasons else "", "")]
        body = [(o.name + tag, fmt(o.value, o.digits), o.unit) for o in self.outputs if o.card]
        return head + body

    def explain(self) -> str:
        e = self.explanation
        lines = [f"{self.title}.", self.banner(), f"Šta je: {e['what']}", f"Zašto je važno: {e['why']}",
                 f"Ako poraste: {e['up']}", f"Ako opadne: {e['down']}", f"Formula: {self.formula}"]
        lines += [f"{o.name}: {us(o.value, o.unit, o.digits)} ({o.status})" for o in self.outputs if o.card]
        return "\n".join(x for x in lines if x)


@dataclass
class Calc:
    id: str
    title: str
    formula: str
    reference: str
    what: str
    why: str
    up: str
    down: str
    inputs: list
    outputs: list
    compute: Callable
    analytic: Callable
    defaults: Callable | None = None
    consistency: Callable | None = None
    say: Callable | None = None

    def spec(self, key: str) -> I:
        return next(i for i in self.inputs if i.key == key)

    def asked(self) -> list:
        return [i for i in self.inputs if i.ask and not i.derived]

    def effective(self, setup: dict, overrides: dict) -> dict:
        out = copy.deepcopy(setup)
        for i in self.inputs:
            if i.key not in overrides:
                continue
            if i.path:
                d = out
                for p in i.path[:-1]:
                    d = d[p]
                d[i.path[-1]] = overrides[i.key]
            elif i.change:
                out = setups.change(out, i.change[0], overrides[i.key], i.change[1])
        return out

    def initial(self, setup: dict) -> dict:
        free = self.defaults(setup) if self.defaults else {}
        out = {}
        for i in self.inputs:
            if i.key in free:
                out[i.key] = free[i.key]
            elif i.path:
                out[i.key] = (get_path(setup, i.path), origin_of(setup, i.path))
            elif i.change:
                out[i.key] = (setups.get(setup, i.change[0], i.change[1]), geometry_origin(setup, i.change[1]))
            else:
                out[i.key] = (None, "pretpostavka")
        return out

    def run(self, setup: dict, overrides: dict | None = None, limits: dict | None = None) -> Result:
        limits = limits if limits is not None else limitlib.load()
        reasons, warnings, findings, checks = [], [], [], []
        given = {}
        for k, x in (overrides or {}).items():
            spec = next((i for i in self.inputs if i.key == k), None)
            try:
                x = float(x)
            except (TypeError, ValueError):
                reasons.append(f"ulaz „{k}“ nije broj")
                continue
            if spec is None:
                reasons.append(f"nepoznat ulaz „{k}“ za proračun {self.id}")
            elif spec.derived:
                reasons.append(f"„{spec.name}“ je izvedena veličina iz geometrije i ne unosi se direktno")
            elif not math.isfinite(x):
                reasons.append(f"ulaz „{spec.name}“ nije konačan broj")
            else:
                given[k] = x
        try:
            eff = self.effective(setup, given)
        except CAUGHT as e:
            reasons.append(f"izmena setupa nije moguća: {e}")
            eff, given = setup, {}
        start, base = self.initial(eff), self.initial(setup)
        vals, v = [], {}
        for i in self.inputs:
            value, origin = start[i.key]
            if i.key in given:
                value, origin = given[i.key], "uneto"
            elif i.path or i.change:
                origin = base[i.key][1]
            v[i.key] = value
            vals.append(Val(i.key, i.name, i.unit, value, origin if value is not None else "nije zadato", i.typ, i.typ_src))
            if value is None:
                if not i.optional:
                    reasons.append(f"nedostaje ulaz „{i.name}“")
                continue
            if not math.isfinite(value) or not i.lo - 1e-6 <= value <= i.hi + 1e-6:
                reasons.append(f"ulaz „{i.name}“ = {us(value, i.unit)} nije fizički moguć (dozvoljeno {i.lo:g} do {i.hi:g} {i.unit})")
            elif i.typ and not i.typ[0] <= value <= i.typ[1]:
                warnings.append(f"ulaz „{i.name}“ = {us(value, i.unit)} je van tipičnog opsega {i.typ[0]:g} do {i.typ[1]:g} ({i.typ_src})")
        raw, outs = {}, []
        if not reasons:
            try:
                raw = dict(self.compute(v, eff))
            except CAUGHT as e:
                reasons.append(f"račun nije uspeo: {e}")
        notes = raw.pop("_notes", [])
        for o in self.outputs:
            x = raw.get(o.key)
            if x is None:
                continue
            if not math.isfinite(x) or not o.sane[0] <= x <= o.sane[1]:
                reasons.append(f"izlaz „{o.name}“ = {us(x, o.unit)} je izvan fizički razumnog opsega ({o.sane[0]:g} do {o.sane[1]:g})")
            lim = limits.get(o.limit)
            if lim:
                ok = lim.holds(x)
                text, status = f"{lim.band()} ({lim.source})", "u opsegu" if ok else ("ispod opsega" if lim.lo is not None and x < lim.lo else "iznad opsega")
                if not ok:
                    findings.append(f"{o.name} = {us(x, o.unit, o.digits)}, dozvoljeno {lim.band()} ({lim.source})")
            elif o.typ:
                ok = o.typ[0] <= x <= o.typ[1]
                text = f"{o.typ[0]:g} do {o.typ[1]:g} {o.unit} ({o.typ_src})".replace("  ", " ")
                status = "u opsegu" if ok else ("ispod opsega" if x < o.typ[0] else "iznad opsega")
                if not ok:
                    warnings.append(f"{o.name} = {us(x, o.unit, o.digits)} je van tipičnog opsega {o.typ[0]:g} do {o.typ[1]:g} ({o.typ_src})")
            else:
                text, status = "nema tipičnog opsega (izvedena veličina)", "nema opsega"
            outs.append(Out(o.key, o.name, o.unit, float(x), text, status, o.digits, o.card))
        try:
            for label, got, want, tol in self.analytic(eff, v, raw):
                ok = math.isclose(got, want, rel_tol=tol, abs_tol=1e-9)
                checks.append((f"analitički slučaj: {label}", ok))
                if not ok:
                    reasons.append(f"analitički slučaj „{label}“ nije prošao (dobijeno {fmt(got, 6)}, očekivano {fmt(want, 6)})")
            if raw and self.consistency:
                for label, ok in self.consistency(v, raw, eff):
                    checks.append((label, ok))
                    if not ok:
                        reasons.append(f"nedoslednost: {label}")
        except CAUGHT as e:
            reasons.append(f"samoprovera nije mogla da se izvrši: {e}")
        except KeyError:
            if raw:
                raise
        if raw and not reasons:
            checks.insert(0, ("ulazi su pozitivni i fizički mogući", True))
            checks.insert(1, ("izlazi su u fizički razumnom opsegu", True))
        said = self.say(v, raw) if raw and self.say else ""
        return Result(self.id, self.title, self.formula, self.reference,
                      {"what": self.what, "why": self.why, "up": self.up, "down": self.down}, vals, outs,
                      not reasons, reasons, checks, warnings, findings, notes, said, raw)


def us(x, unit: str, digits: int = 4) -> str:
    return f"{fmt(x, digits)} {unit}".strip()


def fmt(x, digits: int = 4) -> str:
    if x is None:
        return "—"
    return f"{x:.{digits}g}"


def get_path(data: dict, path: tuple):
    for p in path:
        data = data[p]
    return data


@lru_cache(maxsize=1)
def default_setup() -> dict:
    return setups.load()


def origin_of(setup: dict, path: tuple) -> str:
    try:
        a, b = get_path(setup, path), get_path(default_setup(), path)
    except (KeyError, TypeError):
        return "pretpostavka"
    return "pretpostavka" if a == b or (isinstance(a, float) and math.isclose(a, b, rel_tol=1e-9)) else "iz setupa"


def geometry_origin(setup: dict, axle: str) -> str:
    return "pretpostavka" if setup.get(axle) == default_setup().get(axle) else "iz setupa"

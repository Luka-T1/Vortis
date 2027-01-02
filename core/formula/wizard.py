from __future__ import annotations

import re

from core.formula import calc as calclib
from core.formula.calc_base import fmt, us
from core.formula.voice import number, plain

FAMILY = {"mm": ("len", 1.0), "cm": ("len", 10.0), "m": ("len", 1000.0), "n/mm": ("kr", 1.0), "kn/m": ("kr", 1.0), "n/m": ("kr", 0.001),
          "hz": ("hz", 1.0), "kg": ("kg", 1.0), "deg": ("ang", 1.0), "rad": ("ang", 57.29578), "g": ("g", 1.0), "n": ("n", 1.0),
          "kn": ("n", 1000.0), "nm/deg": ("arb", 1.0), "nm/rad": ("arb", 1 / 57.29578), "m/s": ("v", 1.0), "km/h": ("v", 1 / 3.6),
          "ns/m": ("c", 1.0), "nm": ("tq", 1.0), "%": ("pct", 1.0), "mm/krug": ("mmr", 1.0)}
ALIAS = (("milimetar", "mm"), ("centimetar", "cm"), ("metar", "m"), ("kilogram", "kg"), ("herc", "hz"), ("stepen", "deg"),
         ("radijan", "rad"), ("njutn", "n"), ("posto", "%"), ("procenat", "%"), ("procent", "%"))
HELP = "Reci broj, ili: dalje, preskoči, nazad, objasni mi, prekini wizard."


def canon(unit: str) -> str:
    u = (unit or "").lower().replace("·", "").replace("*", "").replace("°", "deg").replace(" ", "").replace("-", "")
    u = u.replace("n.m", "nm").replace("n/mm2", "n/mm")
    return next((to for stem, to in ALIAS if u.startswith(stem)), u)


def parse_answer(text: str) -> tuple[float, str] | None:
    raw = str(text or "").lower().replace(",", ".").replace("−", "-")
    m = re.search(r"([+-]?\d+(?:\.\d+)?)\s*(%|°|[a-zćčšžđ]+(?:\s*[·*]?\s*[a-z]+)?\s*(?:/\s*[a-z]+)?)?", raw)
    if m:
        unit = (m.group(2) or "").strip()
        unit = unit if canon(unit) in FAMILY or unit == "%" else ""
        value = float(m.group(1))
        return -value if re.search(r"\bminus\s*$", raw[:m.start()]) else value, canon(unit) if unit else ""
    value = number(raw)
    if value is None:
        return None
    words = plain(raw).split()
    found = next((canon(w) for w in words if canon(w) in FAMILY and w not in ("n", "m", "g")), "")
    return value, found


def convert(value: float, said: str, want: str) -> float:
    target = canon(want)
    if not said:
        return value
    if not target:
        if said == "%":
            return value / 100
        raise ValueError(f"Ovde se odgovara bez jedinice, ne u {said}.")
    if said not in FAMILY or target not in FAMILY or FAMILY[said][0] != FAMILY[target][0]:
        raise ValueError(f"Jedinica {said} ne odgovara; očekujem {want}.")
    return value * FAMILY[said][1] / FAMILY[target][1]


class Wizard:
    def __init__(self, desk):
        self.desk = desk
        self.reset()

    def reset(self) -> None:
        self.active, self.calc, self.steps, self.at = False, None, [], 0
        self.values, self.skipped, self.pending = {}, set(), None

    def stop(self) -> str:
        self.reset()
        self.desk.set_actions([])
        return self.desk.say("Wizard", "Wizard je prekinut.")

    def start(self, topic: str) -> str:
        if topic == "sheet":
            self.reset()
            return self.desk.sheet()
        calc = calclib.REGISTRY.get(topic)
        if not calc:
            names = ", ".join(("opruge", "amortizere", "stabilizator", "geometriju", "ackermann", "letvu", "silu na volanu",
                               "prenos", "podešavanje", "setup sheet"))
            return f"Ne znam za koju temu da pokrenem wizard. Mogu za: {names}."
        self.reset()
        self.active, self.calc, self.steps = True, calc, calc.asked()
        intro = f"Wizard: {calc.title}. {calc.what} "
        if not self.steps:
            return intro + self._finish()
        return intro + self._ask()

    def _current(self, key: str):
        cur = self.calc.initial(self.desk.setup)
        value, origin = cur[key]
        if key in self.values:
            value, origin = self.values[key], "uneto"
        return value, origin

    def _ask(self) -> str:
        spec = self.steps[self.at]
        value, origin = self._current(spec.key)
        unit = f" {spec.unit}" if spec.unit else ""
        cur = f"{fmt(value)}{unit}, poreklo: {origin}" if value is not None else "nije zadato (opciono)"
        rng = f" Tipičan opseg {spec.typ[0]:g} do {spec.typ[1]:g}{unit} ({spec.typ_src})." if spec.typ else ""
        text = (f"Pitanje {self.at + 1} od {len(self.steps)}: {spec.name}{' (' + spec.unit + ')' if spec.unit else ''}? "
                f"{spec.info}{rng} Trenutno: {cur}. {HELP}")
        self.desk.set_actions(self.actions())
        return self.desk.say(f"Wizard {self.calc.title}", text)

    def actions(self) -> list:
        return [{"label": "Dalje", "say": "dalje"}, {"label": "Nazad", "say": "nazad"}, {"label": "Preskoči", "say": "preskoči"},
                {"label": "Objasni mi", "say": "objasni mi"}, {"label": "Prekini", "say": "prekini wizard"}]

    def _move(self, to: int) -> str:
        if to < 0:
            return "Ovo je prvo pitanje. " + self._ask()
        if to >= len(self.steps):
            return self._finish()
        self.at = to
        return self._ask()

    def result(self):
        res = calclib.run(self.calc.id, self.desk.setup, self.values, self.desk.home)
        keep = [s.name for s in self.steps if s.key in self.skipped]
        for v in res.inputs:
            if v.key in self.skipped:
                v.origin += " (preskočeno)"
        if keep:
            res.notes.append("Preskočeno, ostaje kako je bilo (pretpostavka ili setup): " + ", ".join(keep) + ".")
        return res

    def _finish(self) -> str:
        res = self.result()
        self.active = False
        self.pending = None
        text = res.summary() + " Reci: objasni mi, za objašnjenje, ili: izvezi, za PDF i Markdown."
        return self.desk.show_result(res, text, [{"label": "Objasni mi", "say": "objasni mi"}, {"label": "Izvezi", "say": "izvezi"}])

    def handle(self, text: str) -> str | None:
        if not self.active:
            return None
        s = plain(text)
        if re.search(r"\b(prekini|zatvori|odustani|stani)\b", s):
            return self.stop()
        if self.pending:
            if re.search(r"\b(da|potvrdi|potvrdjujem|ostavi|u redu)\b", s):
                key, value = self.pending
                self.pending = None
                self.values[key] = value
                return self._move(self.at + 1)
            if re.search(r"\b(ne|nemoj|ponisti)\b", s):
                self.pending = None
                return "Dobro, ne menjam. " + self._ask()
        if re.search(r"\bobjasni\b", s):
            spec = self.steps[self.at]
            return self.desk.say(f"Objašnjenje: {spec.name}", f"{spec.info} Šta radi ceo proračun: {self.calc.what} "
                                 f"Zašto je važno: {self.calc.why} {HELP}")
        if re.search(r"\bizvezi\b|\beksportuj\b", s):
            return self.desk.export(self.result())
        if re.search(r"\bnazad\b", s):
            self.pending = None
            return self._move(self.at - 1)
        if re.search(r"\bpreskoci\b", s):
            self.pending = None
            self.skipped.add(self.steps[self.at].key)
            return self._move(self.at + 1)
        if re.search(r"\bdalje\b", s):
            self.pending = None
            return self._move(self.at + 1)
        return self._answer(text)

    def _answer(self, text: str) -> str:
        spec = self.steps[self.at]
        got = parse_answer(text)
        if got is not None:
            self.pending = None
        if got is None:
            return f"Nisam čuo broj. {HELP}"
        try:
            value = convert(got[0], got[1], spec.unit)
        except ValueError as e:
            return str(e)
        if not spec.lo <= value <= spec.hi:
            return (f"To nije moguće: {spec.name} mora biti između {spec.lo:g} i {spec.hi:g} {spec.unit}, a dobio sam "
                    f"{us(value, spec.unit)}. Probaj ponovo.")
        self.skipped.discard(spec.key)
        if spec.typ and not spec.typ[0] <= value <= spec.typ[1]:
            self.pending = (spec.key, value)
            text = (f"Upozorenje: {us(value, spec.unit)} je van tipičnog opsega {spec.typ[0]:g} do {spec.typ[1]:g} "
                    f"{spec.unit} ({spec.typ_src}). Da li ipak da ostane? Reci da ili ne.")
            self.desk.set_actions([{"label": "Da, ostavi", "say": "da"}, {"label": "Ne", "say": "ne"},
                                   {"label": "Prekini", "say": "prekini wizard"}])
            return self.desk.say(f"Wizard {self.calc.title}", text)
        self.values[spec.key] = value
        return self._move(self.at + 1)

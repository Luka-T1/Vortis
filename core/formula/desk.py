from __future__ import annotations

import copy
import html
import math
import threading
from pathlib import Path

import numpy as np

from core.formula import calc as calclib, importer, kinematics, lapsim, logs, parts, report, scenarios, setup as setups, steering, tire, vehicle, voice
from core.formula.wizard import Wizard
from core.formula.kinematics import GeometryError
from core.formula.setup import SetupError

LABELS = {"ackermann": ("Ackermann", "%"), "caster": ("Caster", "deg"), "camber": ("Camber", "deg"), "toe": ("Trap", "deg"),
          "scrub": ("Scrub radius", "mm"), "kingpin": ("Kingpin", "deg"), "bump_steer": ("Bump steer", "deg/mm"),
          "roll_center": ("Centar valjanja", "mm"), "arb_front": ("Prednji stabilizator", "N·m/deg"),
          "arb_rear": ("Zadnji stabilizator", "N·m/deg"), "spring_front": ("Prednja opruga", "N/mm"),
          "spring_rear": ("Zadnja opruga", "N/mm"), "cg_height": ("Visina težišta", "mm"), "mass": ("Masa", "kg"),
          "front_weight": ("Udeo težine napred", ""), "power_kw": ("Snaga", "kW"), "rack_per_rev": ("Hod letve", "mm/krug")}
INVENTOR_TIMEOUT = 180.0
HOME = ({"label": "Čarobnjaci", "say": "pokreni wizard"}, {"label": "Setup sheet", "say": "setup sheet"},
        {"label": "Design izveštaj", "say": "design izveštaj"}, {"label": "Proveri setup", "say": "proveri setup"})
WIZARDS = (("Opruge", "opruge"), ("Amortizeri", "amortizere"), ("Stabilizator", "stabilizator"), ("Geometrija", "geometriju"),
           ("Ackermann", "ackermann"), ("Letva", "letvu"), ("Sila na volanu", "silu na volanu"), ("Prenos težine", "prenos"),
           ("Podešavanje", "podešavanje"), ("Skidpad", "skidpad"), ("Setup sheet", "setup sheet"))
EVENTS = {"acceleration": "Ubrzanje 75 m", "skidpad": "Skidpad", "autocross": "Autocross", "endurance": "Endurance"}


def _line(title, x, y, sx, sy="", name="", **more) -> dict:
    return {"title": title, "x_label": sx, "y_label": sy,
            "series": [{"name": name, "x": [round(float(v), 4) for v in x], "y": [round(float(v), 5) for v in y]}], **more}


def frames(setup: dict) -> dict:
    out = {}
    for axle in ("front", "rear"):
        c = kinematics.corner(setup, axle)
        p = c.p

        def shot(z, rack=0.0):
            s = c.solve(float(z), float(rack))
            pts = [p["lca_front"], s.lbj, p["lca_rear"], p["uca_front"], s.ubj, p["uca_rear"], s.tie_in, s.tie_out,
                   s.centre, s.axis * 100, s.contact]
            pts += [s.rod_out, s.rod_in, p["rocker_pivot"], s.spring_in, p["spring_ch"]] if c.has_rod else []
            return [[round(float(v), 1) for v in q] for q in pts]

        def safe(values, make):
            rows = []
            for v in values:
                try:
                    rows.append([round(float(v), 1), make(v)])
                except GeometryError:
                    continue
            return rows

        out[axle] = {"travel": safe(np.linspace(-25, 25, 21), shot),
                     "steer": safe(np.linspace(-25, 25, 21), lambda r: shot(0, r)) if axle == "front" else []}
    return {"axles": out, "wheelbase": setup["vehicle"]["wheelbase"], "radius": setup["vehicle"]["wheel_radius"]}


class Desk:
    def __init__(self, show=None, home: Path | None = None):
        self.setup = setups.load()
        self.past: list = []
        self.proposal: dict | None = None
        self.home = home
        self.show = show
        self.inventor = None
        self.last: dict = {}
        self.last_result = None
        self.last_kind = ""
        self._actions: list = []
        self.wizard = Wizard(self)
        self._lock = threading.RLock()

    def _out(self, title: str, text: str, cards=(), charts=(), setup: dict | None = None, actions=HOME) -> str:
        self.last = {"title": title, "text": text, "cards": [list(c) for c in cards], "charts": list(charts), "actions": list(actions),
                     "scene": frames(setup or self.setup), "name": (setup or self.setup)["name"]}
        if self.show:
            self.show(self.last)
        return text

    def command(self, text: str) -> str:
        with self._lock:
            said = self.wizard.handle(text)
            if said is not None:
                return said
        return self.do(voice.parse(text))

    def click(self, said: str) -> str:
        """A panel button: only what the panel currently offers can be pressed."""
        with self._lock:
            if said not in [a.get("say") for a in self.last.get("actions") or []]:
                return ""
            return self.command(said)

    def set_actions(self, actions: list) -> None:
        self._actions = list(actions)

    def say(self, title: str, text: str) -> str:
        return self._out(title, text, actions=self._actions)

    def show_result(self, res, text: str, actions: list) -> str:
        self.last_result, self.last_kind, self._actions = res, "calc", list(actions)
        return self._out(res.title, text, res.cards(), (), actions=actions)

    def export(self, res=None) -> str:
        res = res or self.last_result
        if res is None:
            return "Nema proračuna za izvoz. Reci na primer: izračunaj opruge."
        made = report.export(res, self.home)
        self.last_result, self.last_kind = res, "calc"
        return self._out("Izvoz proračuna", f"Izvezeno: {made['md']} i {made['pdf']}." + ("" if res.reliable else " Izveštaj nosi oznaku da rezultat nije pouzdan."))

    def sheet(self, export: bool = False) -> str:
        if export:
            made = report.export_sheet(self.setup, self.home)
            return self._out("Setup sheet izvezen", f"Setup sheet je izvezen: {made['md']} i {made['pdf']} ({made['pages']} strana).")
        rows = report.sheet_rows(self.setup, self.home)
        key = ("Frekvencija ovešenja napred", "Frekvencija ovešenja pozadi", "Gradijent valjanja", "Camber", "Trap", "Caster", "Odnos upravljanja", "Ackermann iz geometrije")
        cards = [(label, value, unit) for section, label, value, unit, _ in rows if label in key and "pozadi" not in section]
        failed = calclib.failed_limits(self.setup, self.home)
        self.last_kind = "sheet"
        self._actions = [{"label": "Izvezi", "say": "izvezi setup sheet"}]
        text = (f"Setup sheet za {self.setup['name']} ima {len(rows)} podešavanja, svako sa poreklom. "
                + ("Granice koje ne ispunjava: " + "; ".join(failed) + "." if failed else "Sve granice su ispunjene.") + " Reci: izvezi setup sheet.")
        return self._out("Setup sheet", text, cards, actions=self._actions)

    def _op_design(self, o: dict) -> str:
        self.last_kind = "design"
        if o.get("export"):
            made = report.export_design(self.setup, self.home)
            return self._out("Design izveštaj izvezen", f"Design izveštaj je izvezen: {made['md']} i {made['pdf']} ({made['pages']} strana).")
        d = report.design_data(self.setup, self.home)
        bad = [r.title for r in d["runs"] if not r.reliable]
        text = (f"Design izveštaj za {self.setup['name']} ima {len(d['runs'])} proračuna. Pretpostavki među ulazima: {len(d['assumed'])}. "
                + ("Nije pouzdano: " + "; ".join(bad) + ". " if bad else "Svi proračuni su prošli samoproveru. ")
                + ("Granice koje ne ispunjava: " + "; ".join(d["failed"]) + "." if d["failed"] else "Sve granice su ispunjene.")
                + " Reci: izvezi design izveštaj.")
        self._actions = [{"label": "Izvezi", "say": "izvezi design izveštaj"}, *HOME[:2]]
        return self._out("Design izveštaj", text, [(r.title, "pouzdan" if r.reliable else "nije pouzdan", "") for r in d["runs"]],
                         actions=self._actions)

    def _op_calc(self, o: dict) -> str:
        res = calclib.run(o["id"], self.setup, o.get("overrides"), self.home)
        return self.show_result(res, res.summary() + " Reci: objasni mi, ili: izvezi.",
                                [{"label": "Objasni mi", "say": "objasni mi"}, {"label": "Izvezi", "say": "izvezi"}])

    def _op_wizard(self, o: dict) -> str:
        topic = o.get("topic", "")
        if topic:
            return self.wizard.start(topic)
        self.wizard.reset()
        return self._out("Čarobnjaci", "Izaberi temu. Svaki čarobnjak pita korak po korak i na kraju daje proračun.",
                         actions=[{"label": label, "say": f"pokreni wizard za {name}"} for label, name in WIZARDS])

    def _op_wizard_stop(self, _o: dict) -> str:
        if not self.wizard.active:
            return "Nijedan wizard nije aktivan."
        return self.wizard.stop()

    def _op_explain(self, _o: dict) -> str:
        if self.last_result is None:
            return "Nema proračuna koji bih objasnio. Reci na primer: izračunaj opruge."
        return self._out("Objašnjenje: " + self.last_result.title, self.last_result.explain(), self.last_result.cards(),
                         actions=self._actions)

    def _op_export(self, o: dict) -> str:
        if self.last_kind == "design" and not o.get("sheet") and not o.get("calc"):
            return self._op_design({"export": True})
        if o.get("sheet") or (self.last_kind == "sheet" and not o.get("calc")):
            return self.sheet(export=True)
        return self.export()

    def _op_sheet(self, _o: dict) -> str:
        return self.sheet()

    def do(self, order: dict) -> str:
        with self._lock:
            op = order.get("op")
            try:
                if op == "unknown":
                    return order["why"]
                handler = getattr(self, f"_op_{op}", None)
                return handler(order) if handler else f"Nepoznata radnja {op}."
            except (SetupError, GeometryError) as e:
                return f"Ne može: {e}."

    def _keep(self, new: dict) -> None:
        kinematics.corner(new).solve()
        self.past = (self.past + [self.setup])[-20:]
        self.setup = new

    def _with(self, setup: dict, changes: dict) -> dict:
        for k, v in changes.items():
            setup = setups.change(setup, k, v)
        return setup

    def _op_change(self, o: dict) -> str:
        key, axle = o["key"], o.get("axle", "front")
        before = setups.get(self.setup, key, axle)
        step = o["value"]
        if o.get("percent"):
            step *= (1.0 if key == "front_weight" else before) / 100
        value = before + step if o.get("relative") else step
        if key == "front_weight" and value > 1:
            value /= 100
        self._keep(setups.change(self.setup, key, value, axle))
        self.proposal = None
        label, unit = LABELS[key]
        after = setups.get(self.setup, key, axle)
        where = " pozadi" if axle == "rear" and key in setups.GEOMETRY_KEYS else ""
        return self._suspension(f"{label}{where} je sada {after:.4g} {unit}, ranije {before:.4g}.".replace(" ,", ","))

    def _op_import(self, o: dict) -> str:
        tires = o.get("what") == "tire"
        if not tires and o.get("from") == "inventor":
            return self._import_inventor()
        path = importer.folder(self.home) / ("tires.csv" if tires else "hardpoints.csv")
        new, note = (importer.fit_tire if tires else importer.hardpoints)(self.setup, path)
        if not tires:
            return self._propose_points(new, note)
        self._keep(new)
        self.proposal = None
        return self._out("Uvoz guma", note + " Za povratak reci: vrati.")

    def _inventor(self, job, launch: bool = False):
        """Run a job on the Inventor thread; a refusal comes back as a SetupError with the reason."""
        from core.inventor.com import InventorUnavailable
        from core.inventor.ops import ModelError
        from core.inventor.service import _com_message, service

        try:
            return (self.inventor or service().worker.call)(job, launch=launch, timeout=INVENTOR_TIMEOUT)
        except (InventorUnavailable, ModelError) as e:
            raise SetupError(str(e)) from e
        except TimeoutError:
            raise SetupError("Inventor nije odgovorio na vreme") from None
        except Exception as e:
            if type(e).__name__ != "com_error":
                raise
            raise SetupError(f"Inventor je prijavio grešku: {_com_message(e)}") from e

    def _import_inventor(self) -> str:
        from core.inventor import hardpoints

        rows, where = self._inventor(lambda app: hardpoints.read(app, setups.POINTS + setups.ROD_POINTS))
        new, note = importer.points(self.setup, rows)
        return self._propose_points(new, f"{where} {note}")

    def _op_upright(self, o: dict) -> str:
        from core.inventor import upright

        axle, setup = o.get("axle", "front"), self.setup
        made = self._inventor(lambda app: upright.from_setup(app, setup, axle), launch=True)
        s = made["sizes"]
        cards = [("Razmak kugli", f"{math.dist(setup[axle]['lbj'], setup[axle]['ubj']):.2f}", "mm"),
                 ("Zapremina", f"{made['volume_mm3'] / 1000:.1f}", "cm³"),
                 ("Ležaj točka, pretpostavka", f"{s['bearing_bore']:g}", "mm"),
                 ("Otvor za zglob, pretpostavka", f"{s['joint_bore']:g}", "mm"),
                 ("Ploča, pretpostavka", f"{s['plate']:g}", "mm")]
        return self._out("Uspravnik", f"{'Zadnji' if axle == 'rear' else 'Prednji'} levi uspravnik je napravljen u Inventoru iz tačaka "
                         f"setupa {setup['name']}. Svih {len(made['checks'])} provera je prošlo. Položaji zglobova su iz setupa, a prečnici "
                         "i debljine su pretpostavke. Deo nije sačuvan i nije proveren na čvrstoću.", cards)

    def _propose_points(self, new: dict, note: str) -> str:
        moved = parts.moved_points(self.setup, new)
        if not moved:
            self.proposal = None
            return self._out("Uvoz tačaka", note + " Nijedna tačka se ne razlikuje od trenutnog setupa.")
        kinematics.corner(new).solve()
        self.proposal = new
        self._actions = [{"label": "Primeni", "say": "primeni predlog"}]
        cards = [(f"{r['point']} {r['axle']}", f"{r['shift']:.2f}", "mm pomeraj") for r in moved[:8]]
        cards += [(f"{r['name']} {r['axle']}", f"{r['before']:.2f} → {r['length']:.2f}", "mm") for r in parts.changed_parts(self.setup, new)[:8]]
        return self._out("Uvoz tačaka: predlog", f"{note} Pomera se {len(moved)} tačaka, a menja {len(parts.changed_parts(self.setup, new))} "
                         "delova. Setup još nije promenjen. Za prihvatanje reci: primeni predlog.", cards, actions=self._actions)

    def _op_parts(self, o: dict) -> str:
        if o.get("export"):
            return self._out("Popis delova izvezen", f"Popis delova je izvezen: {parts.export(self.setup, self.home)}.")
        rows = parts.bill(self.setup)
        self._actions = [{"label": "Izvezi", "say": "izvezi popis delova"}]
        cards = [(f"{r['qty']}x {r['name']} {r['axle']}", f"{r['length']:.2f}", "mm") for r in rows]
        return self._out("Popis delova", f"Popis delova za {self.setup['name']}: {len(rows)} stavki, {sum(r['qty'] for r in rows)} komada. "
                         "Dužine su između centara zglobova. Reci: izvezi popis delova.", cards, actions=self._actions)

    def _op_undo(self, _o: dict) -> str:
        if not self.past:
            return "Nema izmene koju bih vratio."
        self.setup = self.past.pop()
        return self._suspension("Vraćen je prethodni setup.")

    def _op_apply(self, _o: dict) -> str:
        if not self.proposal:
            return "Nema predloga koji čeka. Prvo pokreni proveru nekog problema."
        self._keep(self.proposal)
        self.proposal = None
        return self._suspension("Predlog je primenjen na trenutni setup.")

    def _op_save(self, o: dict) -> str:
        path = setups.save(self.setup, o["name"], self.home)
        self.setup = dict(self.setup, name=o["name"])
        return f"Setup je sačuvan kao {path.stem}."

    def _op_load(self, o: dict) -> str:
        self._keep(setups.find(o["name"], self.home))
        self.proposal = None
        return self._suspension(f"Učitan je setup {self.setup['name']}.")

    def _op_view(self, o: dict) -> str:
        return {"suspension": self._suspension, "step": self._step, "slalom": self._slalom,
                "tire": self._tire}.get(o.get("view"), self._suspension)()

    def _geometry_cards(self) -> list:
        f = kinematics.corner(self.setup).static()
        return [("Camber", f"{f['camber']:.2f}", "deg"), ("Camber gain", f"{f['camber_gain']:.3f}", "deg/mm"),
                ("Bump steer", f"{f['bump_steer']:.4f}", "deg/mm"), ("Centar valjanja", f"{f['roll_center']:.0f}", "mm"),
                ("Scrub radius", f"{f['scrub']:.0f}", "mm"), ("Caster", f"{f['caster']:.1f}", "deg"),
                ("Trail", f"{f['trail']:.0f}", "mm"), ("Kingpin", f"{f['kingpin']:.1f}", "deg"),
                ("Motion ratio", f"{f['motion_ratio']:.2f}", ""),
                ("Ackermann", f"{steering.effective_ackermann(self.setup):.0f}", "%"),
                ("Odnos upravljanja", f"{steering.ratio(self.setup):.1f}", ":1")]

    def _suspension(self, text: str = "") -> str:
        c = kinematics.corner(self.setup)
        g = kinematics.sweep(c, -25, 25, 21)
        rolls = np.linspace(0, 3, 13)
        charts = [_line("Trap po hodu (bump steer)", g["travel"], g["toe"], "hod [mm]", "deg"),
                  _line("Camber po hodu", g["travel"], g["camber"], "hod [mm]", "deg"),
                  _line("Centar valjanja po valjanju", rolls, [c.roll_center(float(r))[0] for r in rolls], "valjanje [deg]", "mm")]
        return self._out("Ovešenje", text or "Prikazano je prednje i zadnje ovešenje sa krivama prednjeg točka.",
                         self._geometry_cards(), charts)

    def _step(self) -> str:
        car = vehicle.Car(self.setup)
        r = vehicle.step_steer(car)
        bike = vehicle.Bicycle.of(car, 15.0)
        hz = np.linspace(0.2, 8, 40)
        return self._out("Odziv na volan", f"Brzina skretanja dostiže 90 posto za {r['rise'] * 1000:.0f} ms, prebačaj je "
                         f"{r['overshoot']:.0f} posto, a propusni opseg {bike.bandwidth():.1f} Hz.",
                         [("Vreme odziva", f"{r['rise'] * 1000:.0f}", "ms"), ("Prebačaj", f"{r['overshoot']:.0f}", "%"),
                          ("Propusni opseg", f"{bike.bandwidth():.1f}", "Hz"),
                          ("Gradijent podupravljanja", f"{car.understeer_gradient():.2f}", "deg/g")],
                         [_line("Brzina skretanja", r["t"][::4], r["yaw"][::4], "s", "deg/s"),
                          _line("Frekventni odziv", hz, bike.response(hz)[0], "Hz", "1/s")])

    def _slalom(self) -> str:
        r = vehicle.slalom(vehicle.Car(self.setup))
        end = "prednja" if r["limited"] == "front" else "zadnja"
        return self._out("Slalom", f"Najveća brzina kroz slalom na {r['spacing']:.0f} m je {r['speed'] * 3.6:.1f} km/h, a granicu "
                         f"postavlja {end} osovina.", [("Brzina", f"{r['speed'] * 3.6:.1f}", "km/h"), ("Bočno", f"{r['ay']:.2f}", "g")])

    def _tire(self) -> str:
        t, a = self.setup["tire"], np.linspace(0, 14, 57)
        chart = _line("Bočna sila gume", a, [0] * len(a), "klizanje [deg]", "N")
        chart["series"] = [_line("", a, [tire.lateral(t, float(q), fz) for q in a], "", "", f"{fz} N")["series"][0]
                           for fz in (400, 700, 1000, 1300)]
        return self._out("Guma", f"Pri 700 N guma daje {tire.peak_lateral(t, 700):.0f} N bočno, na klizanju od "
                         f"{tire.peak_slip(t, 700):.1f} stepeni.", [("Mi bočno", f"{tire.mu(t, 700):.2f}", "")], [chart])

    def _run_event(self, setup: dict, name: str) -> tuple[str, list, list]:
        r = lapsim.event(setup, name)
        if name == "skidpad":
            return (f"Skidpad: {r['time']:.2f} s po krugu, {r['ay']:.2f} g i {r['speed'] * 3.6:.1f} km/h.",
                    [("Vreme", f"{r['time']:.3f}", "s"), ("Bočno", f"{r['ay']:.2f}", "g"), ("Ugao točkova", f"{r['steer']:.1f}", "deg"),
                     ("Valjanje", f"{r['roll']:.2f}", "deg"), ("Balans", f"{r['balance'] * 100:+.0f}", "%")], [])
        if name == "endurance":
            return (f"Endurance: {r['laps']} krugova, ukupno {r['time'] / 60:.1f} min, potrošnja {r['energy_kwh']:.1f} kWh bez rekuperacije.",
                    [("Krug", f"{r['lap_time']:.2f}", "s"), ("Ukupno", f"{r['time'] / 60:.1f}", "min"),
                     ("Energija", f"{r['energy_kwh']:.1f}", "kWh")], [])
        return (f"{EVENTS[name]}: {r['time']:.2f} s, najveća brzina {r['vmax'] * 3.6:.0f} km/h.",
                [("Vreme", f"{r['time']:.3f}", "s"), ("Najveća brzina", f"{r['vmax'] * 3.6:.0f}", "km/h"),
                 ("Prosek", f"{r['mean'] * 3.6:.0f}", "km/h")],
                [_line("Brzina po stazi", r["s"][::4], r["v"][::4] * 3.6, "m", "km/h")])

    def _op_event(self, o: dict) -> str:
        extra = o.get("with") or {}
        s = self._with(self.setup, extra)
        text, cards, charts = self._run_event(s, o["event"])
        if extra:
            base = lapsim.event(self.setup, o["event"])["time"]
            new = lapsim.event(s, o["event"])["time"]
            said = ", ".join(f"{LABELS[k][0]} {v:g} {LABELS[k][1]}".strip() for k, v in extra.items())
            text += f" Uslov: {said}. Razlika prema trenutnom setupu je {new - base:+.3f} s."
            cards.append(("Prema trenutnom", f"{new - base:+.3f}", "s"))
        return self._out(EVENTS[o["event"]], text, cards, charts, s)

    def _op_compare(self, o: dict) -> str:
        pair = [setups.find(o["a"], self.home), setups.find(o["b"], self.home)]
        rows = {n: [lapsim.event(s, n)["time"] for s in pair] for n in ("acceleration", "skidpad", "autocross")}
        cards = [(f"{EVENTS[n]} {tag}", f"{t:.3f}", "s") for n, ts in rows.items() for tag, t in zip((o["a"], o["b"]), ts)]
        sweeps = [kinematics.sweep(kinematics.corner(s), -25, 25, 21) for s in pair]
        chart = _line("Trap po hodu", sweeps[0]["travel"], sweeps[0]["toe"], "hod [mm]", "deg", o["a"])
        chart["series"] += _line("", sweeps[1]["travel"], sweeps[1]["toe"], "", "", o["b"])["series"]
        d = rows["autocross"][1] - rows["autocross"][0]
        verdict = "Setupovi su praktično jednaki" if abs(d) < 0.01 else f"Brži je {o['a'] if d > 0 else o['b']} za {abs(d):.2f} s"
        return self._out(f"Poređenje {o['a']} i {o['b']}", f"{verdict} na autocrossu. Skidpad: "
                         f"{rows['skidpad'][0]:.2f} prema {rows['skidpad'][1]:.2f} s.", cards, [chart], pair[0])

    def _op_scenario(self, o: dict) -> str:
        r = scenarios.run(o["scenario"], self.setup)
        self.proposal = copy.deepcopy(r.fixed) if r.problem else None
        text = f"{r.finding} {r.advice}"
        cards = [("Pre", f"{r.before:.4g}", r.unit)]
        if r.problem:
            cards.append(("Posle", f"{r.after:.4g}", r.unit))
            text += " Reci: primeni predlog, ako želiš ovu izmenu."
        charts = []
        if r.key == "bump_steer":
            for tag, s in (("sada", self.setup), ("predlog", r.fixed)):
                g = kinematics.sweep(kinematics.corner(s), -25, 25, 21)
                charts.append(_line("Trap po hodu", g["travel"], g["toe"], "hod [mm]", "deg", tag))
            charts[0]["series"] += charts.pop()["series"] if r.problem else []
            charts = charts[:1]
        return self._out(r.title, text, cards, charts)

    def _op_check(self, _o: dict) -> str:
        rows = scenarios.run_all(self.setup)
        bad = [r for r in rows if r.problem]
        text = "Nijedan od devet standardnih problema nije nađen." if not bad else "Nađeno: " + "; ".join(r.title for r in bad) + "."
        return self._out("Provera setupa", text, [(r.title, "PROBLEM" if r.problem else "OK", "") for r in rows])

    def _op_log(self, o: dict) -> str:
        ratio = steering.ratio(self.setup)
        base = self.setup["vehicle"]["wheelbase"] / 1000
        rows = [logs.summary(logs.load(p), ratio, base) for p in (o["path"], o.get("other")) if p]
        made = logs.report(*rows, folder=(self.home or setups.HOME) / "reports")
        charts = []
        if made["delta"]:
            charts = [_line("Razlika vremena", made["delta"]["d"], made["delta"]["delta"], "m", "s")]
        return self._out("Izveštaj posle testa", f"{made['verdict']} Izveštaj: {made['path']}",
                         [(f"Najbolji {r['name'][:14]}", f"{r['best']:.3f}", "s") for r in rows], charts)


_DESK: Desk | None = None


def _hud(result: dict) -> None:
    from core import lab
    from gui import web_hud

    opened = lab.open_lab("formula", {}, result)
    web_hud.show_doc(f"FORMULA · {html.escape(result['title'])}", tag="FORMULA", html=opened["html"])


def desk() -> Desk:
    global _DESK
    if _DESK is None:
        _DESK = Desk(show=_hud)
    return _DESK

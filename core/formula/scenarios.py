from __future__ import annotations

import copy
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import brentq

from core.formula import kinematics, setup as setups, steering
from core.formula.kinematics import GeometryError
from core.formula.vehicle import G, Car

CURB = -800.0


@dataclass
class Result:
    key: str
    title: str
    problem: bool
    finding: str
    advice: str
    metric: str
    unit: str
    before: float
    after: float
    fixed: dict
    numbers: dict = field(default_factory=dict)


def exit_balance(setup: dict, radius: float = 12.0, ax: float = 3.0) -> float:
    car = Car(setup)
    top = car.limit(radius=radius)
    part = car.steady(0.8 * top.ay, top.speed * 0.8 ** 0.5, ax)
    if not part.ok:
        raise GeometryError("the car cannot hold the corner exit")
    return part.balance


def _share(setup: dict, share: float, total: float) -> dict:
    out = copy.deepcopy(setup)
    out["vehicle"]["arb_front"], out["vehicle"]["arb_rear"] = total * share, total * (1 - share)
    return out


def _solve_share(setup: dict, measure, target: float) -> dict:
    total = max(300.0, setup["vehicle"]["arb_front"] + setup["vehicle"]["arb_rear"])
    for size in (total, total * 1.5, total * 2.2):
        lo, hi = measure(_share(setup, 0.0, size)) - target, measure(_share(setup, 1.0, size)) - target
        if lo * hi <= 0:
            q = brentq(lambda s: measure(_share(setup, s, size)) - target, 0.0, 1.0, xtol=1e-3)
            return _share(setup, float(q), size)
    return _share(setup, 0.0 if abs(lo) < abs(hi) else 1.0, size)


def _bars(s: dict) -> str:
    v = s["vehicle"]
    return f"stabilizator napred {v['arb_front']:.0f}, pozadi {v['arb_rear']:.0f} N·m/deg"


def balance(setup: dict) -> Result:
    before = exit_balance(setup)
    bad = abs(before) > 0.06
    fixed = _solve_share(setup, exit_balance, 0.02) if bad else setup
    kind = "podupravljanje" if before > 0 else "preupravljanje"
    return Result("balance", "Balans na izlazu iz krivine", bad,
                  f"Na izlazu se javlja {kind}: prednje gume troše {before * 100:+.0f} procentnih poena prijanjanja više od zadnjih."
                  if bad else "Balans na izlazu je blizu neutralnog.",
                  f"Preraspodeli krutost: {_bars(fixed)}." if bad else "Ne menjaj ništa.",
                  "razlika iskorišćenja napred minus pozadi", "", before, exit_balance(fixed) if bad else before, fixed)


def bump_steer(setup: dict) -> Result:
    before = kinematics.corner(setup).bump_steer()
    bad = abs(before) > 0.006
    fixed = setups.change(setup, "bump_steer", 0.0) if bad else setup
    move = fixed["front"]["tie_in"][2] - setup["front"]["tie_in"][2]
    return Result("bump_steer", "Bump steer", bad,
                  f"Trap se menja {before:+.4f} deg po milimetru hoda, to jest {abs(before) * 25:.2f} deg na 25 mm.",
                  f"Pomeri unutrašnju tačku spone za {move:+.1f} mm po visini." if bad else "U granici je, ne menjaj.",
                  "promena trapa po hodu", "deg/mm", before, kinematics.corner(fixed).bump_steer(), fixed)


def scrub(setup: dict) -> Result:
    before = kinematics.corner(setup).solve().scrub
    bad = abs(before) > 35
    fixed = setups.change(setup, "scrub", 20.0) if bad else setup
    a, b = steering.kickback(setup, CURB), steering.kickback(fixed, CURB)
    return Result("scrub", "Scrub radius", bad, f"Scrub radius je {before:.0f} mm.",
                  f"Promeni ofset naplatka za {20 - before:+.0f} mm; udar na volanu pada sa {a['hand_force']:.0f} na {b['hand_force']:.0f} N."
                  if bad else "U granici je (do 35 mm).",
                  "scrub radius", "mm", before, kinematics.corner(fixed).solve().scrub, fixed,
                  {"kick_before": a["hand_force"], "kick_after": b["hand_force"]})


def front_grip(setup: dict, radius: float = 9.125) -> float:
    car = Car(setup)
    from core.formula import tire

    speed = (1.2 * G * radius) ** 0.5
    loads, att = car.loads(1.2 * G, speed), car.attitude(1.2 * G)
    yaw = speed / radius
    best = 0.0
    for steer in np.arange(6.0, 26.0, 0.5):
        dl, dr = car.wheel_steer(float(steer))
        total = 0.0
        for i, d, y in ((0, dl, car.track[0] / 2), (1, dr, -car.track[0] / 2)):
            slip = d + att[i][1] - float(np.degrees(np.arctan2(yaw * car.a, speed - yaw * y)))
            total += tire.lateral(car.t, slip, loads[i], att[i][0])
        best = max(best, total)
    return best


def ackermann(setup: dict) -> Result:
    now = steering.effective_ackermann(setup)

    def grip(p):
        s = copy.deepcopy(setup)
        s["steering"]["ackermann"] = float(p)
        return front_grip(s)

    grid = np.arange(-60, 161, 10)
    values = [grip(p) for p in grid]
    best = float(grid[int(np.argmax(values))])
    before, top = grip(now), max(values)
    loss = 100 * (1 - before / top)
    bad = loss > 0.5
    fixed = setup
    if bad:
        fixed = copy.deepcopy(setup)
        fixed["steering"]["ackermann"] = best
    after = 100 * (1 - front_grip(fixed) / top)
    return Result("ackermann", "Ackermann za skidpad", bad,
                  f"Ackermann je {now:.0f}%. Na skidpadu se gubi {loss:.1f}% bočne sile prednje osovine u odnosu na najbolji.",
                  f"Postavi Ackermann na oko {best:.0f}%." if bad else "Blizu je najboljeg, ne menjaj.",
                  "izgubljena bočna sila napred", "%", loss, after, fixed, {"ackermann": now, "best": best})


def hand_force(setup: dict, radius: float = 9.125) -> float:
    from core.formula import tire

    car = Car(setup)
    top = car.limit(radius=radius)
    best = 0.0
    for part in (0.5, 0.7, 0.85):
        s = car.steady(part * top.ay, top.speed * part ** 0.5)
        if not s.ok:
            continue
        sides = [(0.0, s.lateral[i], s.loads[i], tire.aligning(car.t, s.slips[i], s.loads[i], s.lateral[i])) for i in (0, 1)]
        best = max(best, steering.effort(setup, s.steer, *sides)["hand_force"])
    return best


def heavy_steering(setup: dict, limit: float = 100.0) -> Result:
    before = hand_force(setup)
    bad = before > limit
    fixed, steps = setup, []
    if bad:
        now = kinematics.corner(setup).solve().caster
        if now > 4:
            try:
                fixed = setups.change(fixed, "caster", 4.0)
                steps.append(f"smanji caster sa {now:.1f} na 4 stepena")
            except (GeometryError, setups.SetupError):
                pass
        force = hand_force(fixed)
        if force > limit * 0.95:
            rack = max(45.0, fixed["steering"]["rack_per_rev"] * limit * 0.9 / force)
            fixed = setups.change(fixed, "rack_per_rev", rack)
            steps.append(f"smanji hod letve na {rack:.0f} mm po krugu")
    return Result("heavy_steering", "Težak volan", bad, f"Najveća sila na obodu volana je {before:.0f} N.",
                  ("Predlog: " + ", pa ".join(steps) + ".") if bad else f"Ispod {limit:.0f} N, ne menjaj.",
                  "sila na volanu", "N", before, hand_force(fixed) if bad else before, fixed)


def roll_migration(setup: dict, roll: float = 2.0) -> float:
    c = kinematics.corner(setup)
    return c.roll_center(roll)[0] - c.roll_center(0.0)[0]


def roll_center(setup: dict) -> Result:
    before = roll_migration(setup)
    height = kinematics.corner(setup).roll_center()[0]
    bad = abs(before) > 20 or not -20 <= height <= 60
    fixed, best = setup, 1e9
    if bad:
        for up in range(-40, 41, 10):
            for low in range(-40, 41, 10):
                s = copy.deepcopy(setup)
                for k in ("uca_front", "uca_rear"):
                    s["front"][k][2] += up
                for k in ("lca_front", "lca_rear"):
                    s["front"][k][2] += low
                try:
                    h = kinematics.corner(s).roll_center()[0]
                    move = abs(roll_migration(s))
                except GeometryError:
                    continue
                if 0 <= h <= 60 and move < best - 1e-6:
                    fixed, best = s, move
        try:
            fixed = setups.change(fixed, "bump_steer", 0.0)
            if not 0 <= kinematics.corner(fixed).roll_center()[0] <= 60:
                fixed = setups.change(fixed, "roll_center", 25.0)
        except (GeometryError, setups.SetupError):
            pass
    c = kinematics.corner(setup)
    up = fixed["front"]["uca_front"][2] - setup["front"]["uca_front"][2]
    low = fixed["front"]["lca_front"][2] - setup["front"]["lca_front"][2]
    return Result("roll_center", "Migracija centra valjanja", bad,
                  f"Centar valjanja je na {c.roll_center()[0]:.0f} mm i pomeri se {before:+.0f} mm po visini na 2 stepena valjanja.",
                  f"Pomeri unutrašnje tačke gornje viljuške za {up:+.0f} mm i donje za {low:+.0f} mm po visini." if bad
                  else "Migracija je mala, ne menjaj.",
                  "pomeraj centra valjanja", "mm", before, roll_migration(fixed), fixed)


def outer_lean(setup: dict) -> float:
    car = Car(setup)
    return car.limit(radius=9.125).leans[1]


def camber(setup: dict) -> Result:
    before = outer_lean(setup)
    best = setup["tire"]["camber_opt"]
    bad = before < best - 1.5
    fixed = setup
    if bad:
        fixed = setups.change(setup, "camber", max(-5.0, setup["front"]["static_camber"] - (best - before)))
        fixed = setups.change(fixed, "camber", max(-5.0, fixed["front"]["static_camber"] - (best - outer_lean(fixed))))
    return Result("camber", "Camber spoljne gume u krivini", bad,
                  f"Spoljna prednja guma je u krivini nagnuta {before:+.1f} deg ka unutra, a najbolje je {best:.1f}.",
                  f"Postavi statički camber na {fixed['front']['static_camber']:.1f} deg." if bad else "Nagib je dobar, ne menjaj.",
                  "nagib spoljne gume", "deg", before, outer_lean(fixed) if bad else before, fixed)


def transfer_share(setup: dict) -> float:
    front, rear = Car(setup).transfer(G)
    return front / (front + rear)


def load_transfer(setup: dict) -> Result:
    target = setup["vehicle"]["front_weight"] + 0.04
    before = transfer_share(setup)
    bad = abs(before - target) > 0.07
    fixed = _solve_share(setup, transfer_share, target) if bad else setup
    roll = float(np.degrees(Car(setup).roll_angle(G)))
    return Result("load_transfer", "Prenos opterećenja i stabilizatori", bad,
                  f"Prednja osovina nosi {before * 100:.0f}% prenosa, a cilj je {target * 100:.0f}%. Valjanje je {roll:.2f} deg/g.",
                  f"Promeni: {_bars(fixed)}." if bad else "Raspodela je dobra, ne menjaj.",
                  "udeo prenosa napred", "", before, transfer_share(fixed), fixed, {"target": target, "roll": roll})


def kickback(setup: dict, limit: float = 50.0) -> Result:
    before = steering.kickback(setup, CURB)["hand_force"]
    bad = before > limit
    fixed, steps = setup, []
    if bad:
        now = kinematics.corner(setup).solve().scrub
        goal = max(8.0, abs(now) * limit * 0.8 / before)
        fixed = setups.change(fixed, "scrub", goal)
        steps.append(f"smanji scrub radius sa {now:.0f} na {goal:.0f} mm")
        if abs(kinematics.corner(fixed).bump_steer()) > 0.006:
            fixed = setups.change(fixed, "bump_steer", 0.0)
            steps.append("ukloni bump steer")
    return Result("kickback", "Trzanje volana i kickback", bad,
                  f"Udar od {abs(CURB):.0f} N na jedan točak daje {before:.0f} N na obodu volana.",
                  ("Predlog: " + ", pa ".join(steps) + ". Proveri i zazor u sponama.") if bad else "U granici je, ne menjaj.",
                  "udar na volanu", "N", before, steering.kickback(fixed, CURB)["hand_force"], fixed)


SCENARIOS = {"balance": balance, "bump_steer": bump_steer, "scrub": scrub, "ackermann": ackermann,
             "heavy_steering": heavy_steering, "roll_center": roll_center, "camber": camber,
             "load_transfer": load_transfer, "kickback": kickback}


def run(name: str, setup: dict) -> Result:
    if name not in SCENARIOS:
        raise setups.SetupError(f"unknown scenario {name}; use {', '.join(SCENARIOS)}")
    return SCENARIOS[name](setup)


def run_all(setup: dict) -> list[Result]:
    return [f(setup) for f in SCENARIOS.values()]


def main(argv=None) -> int:
    import argparse
    import sys

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")

    ap = argparse.ArgumentParser(prog="python -m core.formula.scenarios")
    ap.add_argument("scenario", choices=[*SCENARIOS, "all"])
    ap.add_argument("--setup", default="")
    a = ap.parse_args(argv)
    s = setups.load(a.setup or None)
    for r in (run_all(s) if a.scenario == "all" else [run(a.scenario, s)]):
        print(f"{r.title}: {'PROBLEM' if r.problem else 'OK'}\n  {r.finding}\n  {r.advice}")
        if r.problem:
            print(f"  {r.metric}: {r.before:.4g} -> {r.after:.4g} {r.unit}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

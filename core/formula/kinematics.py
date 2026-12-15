from __future__ import annotations

import copy
import json
import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
from scipy.optimize import brentq


class GeometryError(ValueError):
    pass


def _unit(v):
    n = float(np.linalg.norm(v))
    if n < 1e-9:
        raise GeometryError("two hardpoints are in the same place")
    return v / n


def _rotate(p, origin, axis, angle):
    d = p - origin
    c, s = math.cos(angle), math.sin(angle)
    return origin + d * c + np.cross(axis, d) * s + axis * float(axis @ d) * (1 - c)


def _hinge_angle(p, origin, axis, centre, length, near=0.0):
    d = p - origin
    along = axis * float(axis @ d)
    radial = d - along
    side = np.cross(axis, radial)
    base = origin + along - centre
    a, b = 2 * float(base @ radial), 2 * float(base @ side)
    c = length ** 2 - float(base @ base) - float(radial @ radial)
    amp = math.hypot(a, b)
    if amp < 1e-9 or abs(c) > amp:
        raise GeometryError("the linkage cannot reach this position")
    mid, half = math.atan2(b, a), math.acos(c / amp)
    options = [math.remainder(mid + s * half - near, 2 * math.pi) + near for s in (1, -1)]
    return min(options, key=lambda t: abs(t - near))


def _trilaterate(p1, r1, p2, r2, p3, r3, side):
    ex = _unit(p2 - p1)
    i = float(ex @ (p3 - p1))
    ey = _unit(p3 - p1 - i * ex)
    ez = np.cross(ex, ey)
    d = float(np.linalg.norm(p2 - p1))
    j = float(ey @ (p3 - p1))
    x = (r1 ** 2 - r2 ** 2 + d ** 2) / (2 * d)
    y = (r1 ** 2 - r3 ** 2 + i ** 2 + j ** 2) / (2 * j) - i / j * x
    z2 = r1 ** 2 - x ** 2 - y ** 2
    if z2 < 0:
        raise GeometryError("the tie rod cannot reach this position")
    return p1 + x * ex + y * ey + side * math.sqrt(z2) * ez


def _frame(a, b, c):
    ex = _unit(b - a)
    ez = _unit(np.cross(ex, c - a))
    return np.column_stack((ex, np.cross(ez, ex), ez))


@dataclass
class State:
    travel: float
    rack: float
    camber: float
    toe: float
    caster: float
    kingpin: float
    scrub: float
    trail: float
    contact: np.ndarray
    centre: np.ndarray
    axis: np.ndarray
    lbj: np.ndarray
    ubj: np.ndarray
    tie_in: np.ndarray
    tie_out: np.ndarray
    spring: float
    rod_out: np.ndarray
    rod_in: np.ndarray
    spring_in: np.ndarray


class Corner:
    def __init__(self, pts: dict, radius: float):
        self.raw = pts
        self.p = {k: np.array(v, float) for k, v in pts.items() if isinstance(v, (list, tuple))}
        self.radius = float(radius)
        p = self.p
        self.l_axis = _unit(p["lca_front"] - p["lca_rear"])
        self.u_axis = _unit(p["uca_front"] - p["uca_rear"])
        self.upright = float(np.linalg.norm(p["ubj"] - p["lbj"]))
        self.tie = float(np.linalg.norm(p["tie_in"] - p["tie_out"]))
        self.out_l = float(np.linalg.norm(p["tie_out"] - p["lbj"]))
        self.out_u = float(np.linalg.norm(p["tie_out"] - p["ubj"]))
        if self.upright < 1 or self.tie < 1:
            raise GeometryError("the upright or the tie rod has no length")
        self.side = 1
        a = _trilaterate(p["lbj"], self.out_l, p["ubj"], self.out_u, p["tie_in"], self.tie, 1)
        if np.linalg.norm(a - p["tie_out"]) > 1e-3:
            self.side = -1
        g, t = math.radians(pts["static_camber"]), math.radians(pts["static_toe"])
        self.axis0 = np.array([math.cos(g) * math.sin(t), math.cos(g) * math.cos(t), -math.sin(g)])
        self.f0 = _frame(p["lbj"], p["ubj"], p["tie_out"])
        self.has_rod = all(k in p for k in ("rod_out", "rocker_pivot", "rocker_axis", "rod_in", "spring_in", "spring_ch"))
        if self.has_rod:
            self.r_axis = _unit(p["rocker_axis"])
            self.rod = float(np.linalg.norm(p["rod_in"] - p["rod_out"]))
        self._memo: dict = {}

    def _pose(self, phi: float, rack: float):
        p = self.p
        lbj = _rotate(p["lbj"], p["lca_rear"], self.l_axis, phi)
        psi = _hinge_angle(p["ubj"], p["uca_rear"], self.u_axis, lbj, self.upright, phi)
        ubj = _rotate(p["ubj"], p["uca_rear"], self.u_axis, psi)
        tie_in = p["tie_in"] + np.array([0.0, rack, 0.0])
        tie_out = _trilaterate(lbj, self.out_l, ubj, self.out_u, tie_in, self.tie, self.side)
        turn = _frame(lbj, ubj, tie_out) @ self.f0.T
        centre = lbj + turn @ (p["wheel_center"] - p["lbj"])
        return lbj, ubj, psi, tie_in, tie_out, turn, centre

    def solve(self, travel: float = 0.0, rack: float = 0.0) -> State:
        key = (round(travel, 6), round(rack, 6))
        if key in self._memo:
            return self._memo[key]
        p = self.p
        target = p["wheel_center"][2] + travel
        arm = abs(p["lbj"][1] - p["lca_rear"][1]) or 1.0

        def miss(phi):
            return self._pose(phi, rack)[6][2] - target

        guess = travel / arm
        phi = None
        for width in (0.02, 0.06, 0.15, 0.3):
            try:
                lo, hi = miss(guess - width), miss(guess + width)
            except GeometryError:
                break
            if lo * hi <= 0:
                phi = brentq(miss, guess - width, guess + width, xtol=1e-13, rtol=1e-14)
                break
        if phi is None:
            raise GeometryError(f"the wheel cannot travel {travel:g} mm with the rack at {rack:g} mm")
        lbj, ubj, psi, tie_in, tie_out, turn, centre = self._pose(phi, rack)
        axis = turn @ self.axis0
        up = np.array([0.0, 0.0, 1.0])
        contact = centre - self.radius * _unit(up - axis * float(axis @ up))
        dz = ubj[2] - lbj[2]
        s = (contact[2] - lbj[2]) / dz
        ground = lbj + s * (ubj - lbj)
        spring, rod_out, rod_in, spring_in = 0.0, None, None, None
        if self.has_rod:
            on = self.raw.get("rod_on", "lca")
            if on == "lca":
                rod_out = _rotate(p["rod_out"], p["lca_rear"], self.l_axis, phi)
            elif on == "uca":
                rod_out = _rotate(p["rod_out"], p["uca_rear"], self.u_axis, psi)
            else:
                rod_out = lbj + turn @ (p["rod_out"] - p["lbj"])
            rock = _hinge_angle(p["rod_in"], p["rocker_pivot"], self.r_axis, rod_out, self.rod)
            rod_in = _rotate(p["rod_in"], p["rocker_pivot"], self.r_axis, rock)
            spring_in = _rotate(p["spring_in"], p["rocker_pivot"], self.r_axis, rock)
            spring = float(np.linalg.norm(spring_in - p["spring_ch"]))
        st = State(travel, rack, -math.degrees(math.asin(max(-1.0, min(1.0, axis[2])))),
                   math.degrees(math.atan2(axis[0], axis[1])), math.degrees(math.atan2(lbj[0] - ubj[0], dz)),
                   math.degrees(math.atan2(lbj[1] - ubj[1], dz)), float(contact[1] - ground[1]),
                   float(ground[0] - contact[0]), contact, centre, axis, lbj, ubj, tie_in, tie_out,
                   spring, rod_out, rod_in, spring_in)
        if len(self._memo) > 4000:
            self._memo.clear()
        self._memo[key] = st
        return st

    def slope(self, travel: float = 0.0, h: float = 0.5) -> float:
        a, b = self.solve(travel - h).contact, self.solve(travel + h).contact
        return float((b[1] - a[1]) / (b[2] - a[2]))

    def motion_ratio(self, travel: float = 0.0, h: float = 0.5) -> float:
        if not self.has_rod:
            return 1.0
        return abs(self.solve(travel + h).spring - self.solve(travel - h).spring) / (2 * h)

    def bump_steer(self, span: float = 20.0) -> float:
        return (self.solve(span).toe - self.solve(-span).toe) / (2 * span)

    def camber_gain(self, h: float = 1.0) -> float:
        return (self.solve(h).camber - self.solve(-h).camber) / (2 * h)

    def roll_center(self, roll: float = 0.0, heave: float = 0.0) -> tuple[float, float]:
        half = self.solve(0.0).contact[1]
        lean = math.radians(roll)
        dz = half * math.tan(lean)
        left, right = self.solve(heave + dz), self.solve(heave - dz)
        a, b = left.contact, right.contact
        ml, mr = self.slope(heave + dz), self.slope(heave - dz)
        p1 = np.array([a[1], a[2]])
        p2 = np.array([-b[1], b[2]])
        d1, d2 = np.array([1.0, -ml]), np.array([1.0, mr])
        det = d1[0] * -d2[1] + d2[0] * d1[1]
        if abs(det) < 1e-9:
            return 0.0, 0.0
        r = p2 - p1
        t = (r[0] * -d2[1] + d2[0] * r[1]) / det
        hit = p1 + t * d1
        along = _unit(p1 - p2)
        normal = np.array([-along[1], along[0]])
        mid = (p1 + p2) / 2
        return float((hit - mid) @ normal), float((hit - mid) @ along)

    def static(self) -> dict:
        s = self.solve()
        return {"camber": s.camber, "toe": s.toe, "caster": s.caster, "kingpin": s.kingpin, "scrub": s.scrub,
                "trail": s.trail, "half_track": float(s.contact[1]), "camber_gain": self.camber_gain(),
                "bump_steer": self.bump_steer(), "roll_center": self.roll_center()[0],
                "motion_ratio": self.motion_ratio()}


@lru_cache(maxsize=128)
def _cached(blob: str, radius: float) -> Corner:
    return Corner(json.loads(blob), radius)


def corner(setup: dict, axle: str = "front") -> Corner:
    return _cached(json.dumps(setup[axle], sort_keys=True), float(setup["vehicle"]["wheel_radius"]))


def sweep(c: Corner, lo: float = -30, hi: float = 30, n: int = 25) -> dict:
    out = {k: [] for k in ("travel", "camber", "toe", "roll_center", "motion_ratio", "scrub", "caster")}
    for z in np.linspace(lo, hi, n):
        s = c.solve(float(z))
        out["travel"].append(float(z))
        out["camber"].append(s.camber)
        out["toe"].append(s.toe)
        out["scrub"].append(s.scrub)
        out["caster"].append(s.caster)
        out["motion_ratio"].append(c.motion_ratio(float(z)))
        out["roll_center"].append(c.roll_center(0.0, float(z))[0])
    return out


def _search(make, measure, target: float, lo: float, hi: float, what: str, steps: int = 17):
    values = []
    for q in np.linspace(lo, hi, steps):
        try:
            values.append((float(q), measure(make(float(q))) - target))
        except GeometryError:
            values.append((float(q), None))
    pairs = [(a, b) for (a, fa), (b, fb) in zip(values, values[1:])
             if fa is not None and fb is not None and fa * fb <= 0]
    if not pairs:
        raise GeometryError(f"{what} {target:g} is out of reach for these hardpoints")
    last = min(pairs, key=lambda ab: abs(ab[0] + ab[1]))
    return brentq(lambda q: measure(make(q)) - target, *last, xtol=1e-9)


def retarget(pts: dict, key: str, value: float, radius: float) -> dict:
    out = copy.deepcopy(pts)
    if key in ("camber", "toe"):
        out[f"static_{key}"] = float(value)
        return out
    dz = out["ubj"][2] - out["lbj"][2]
    keep = Corner(pts, radius).bump_steer() if key != "bump_steer" else None
    if key == "caster":
        mid = (out["ubj"][0] + out["lbj"][0]) / 2
        half = math.tan(math.radians(value)) * dz / 2
        out["lbj"][0], out["ubj"][0] = mid + half, mid - half
    elif key == "kingpin":
        out["ubj"][1] = out["lbj"][1] - math.tan(math.radians(value)) * dz
    elif key == "scrub":
        out["wheel_center"][1] += value - Corner(out, radius).solve().scrub
    elif key == "bump_steer":
        def lift(q):
            t = copy.deepcopy(pts)
            t["tie_in"][2] += q
            return t

        return lift(_search(lift, lambda t: Corner(t, radius).bump_steer(), value, -60, 60, "bump steer"))
    elif key == "roll_center":
        def drop(q):
            t = copy.deepcopy(pts)
            t["lca_front"][2] += q
            t["lca_rear"][2] += q
            return t

        aim = value
        for _ in range(4):
            q = _search(drop, lambda t: Corner(t, radius).roll_center()[0], aim, -80, 80, "roll centre")
            out = drop(q)
            try:
                out = retarget(out, "bump_steer", keep, radius)
            except GeometryError:
                return out
            off = value - Corner(out, radius).roll_center()[0]
            if abs(off) < 0.01:
                break
            aim += off
        return out
    else:
        raise GeometryError(f"unknown geometry parameter {key}")
    Corner(out, radius).solve()
    try:
        return retarget(out, "bump_steer", keep, radius)
    except GeometryError:
        return out

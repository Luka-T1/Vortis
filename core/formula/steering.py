from __future__ import annotations

import copy
import math

import numpy as np
from scipy.optimize import brentq

from core.formula import kinematics
from core.formula.kinematics import Corner, GeometryError

REFERENCE_STEER = 20.0


def track(setup: dict, axle: str = "front") -> float:
    return 2 * float(kinematics.corner(setup, axle).solve().contact[1])


def wheel_angles(setup: dict, rack: float) -> tuple[float, float]:
    c = kinematics.corner(setup, "front")
    base = c.solve().toe
    return -(c.solve(0.0, rack).toe - base), c.solve(0.0, -rack).toe - base


def ideal_outer(inner: float, wheelbase: float, width: float) -> float:
    t = math.radians(abs(inner))
    if t < 1e-9:
        return 0.0
    return math.degrees(math.atan(1 / (1 / math.tan(t) + width / wheelbase)))


def percent(inner: float, outer: float, wheelbase: float, width: float) -> float:
    gap = inner - ideal_outer(inner, wheelbase, width)
    return 100 * (inner - outer) / gap if gap > 1e-9 else 0.0


def split(mean: float, pct: float, wheelbase: float, width: float) -> tuple[float, float]:
    m = math.radians(abs(mean))
    if m < 1e-9:
        return 0.0, 0.0
    aim = m
    for _ in range(8):
        radius = wheelbase / math.tan(aim)
        a, b = math.atan(wheelbase / max(1e-3, radius - width / 2)), math.atan(wheelbase / (radius + width / 2))
        aim = max(aim / 2, aim + m - (a + b) / 2)
    inner, outer = math.degrees(a), math.degrees(b)
    half = (inner - outer) / 2 * pct / 100
    return abs(mean) + half, abs(mean) - half


def rack_for(setup: dict, mean: float) -> float:
    limit = setup["steering"]["rack_travel"]
    if abs(mean) < 1e-9:
        return 0.0

    def miss(r):
        a, b = wheel_angles(setup, r)
        return abs(a + b) / 2 - abs(mean)

    for top in np.linspace(limit * 1.5, limit * 0.2, 14):
        try:
            if miss(float(top)) >= 0:
                return float(brentq(miss, 0.0, float(top), xtol=1e-6))
        except GeometryError:
            continue
    raise GeometryError(f"the rack cannot steer the wheels to {mean:g} degrees")


def geometric_ackermann(setup: dict, mean: float = REFERENCE_STEER) -> float:
    for m in (mean, mean * 0.75, mean * 0.5, mean * 0.25):
        try:
            left, right = wheel_angles(setup, rack_for(setup, m))
        except GeometryError:
            continue
        inner, outer = (left, right) if left + right > 0 else (-right, -left)
        return percent(inner, outer, setup["vehicle"]["wheelbase"], track(setup))
    raise GeometryError("the steering does not move the wheels")


def effective_ackermann(setup: dict) -> float:
    asked = setup["steering"].get("ackermann")
    return float(asked) if asked is not None else geometric_ackermann(setup)


def fit_ackermann(setup: dict, pct: float) -> dict:
    radius = setup["vehicle"]["wheel_radius"]
    bump = kinematics.corner(setup, "front").bump_steer()

    def make(q):
        s = copy.deepcopy(setup)
        s["steering"]["ackermann"] = None
        s["front"]["tie_out"][1] += q
        return s

    q = kinematics._search(make, geometric_ackermann, pct, -45, 45, "Ackermann", 13)
    out = make(q)
    try:
        out["front"] = kinematics.retarget(out["front"], "bump_steer", bump, radius)
    except GeometryError:
        pass
    return out


def ratio(setup: dict) -> float:
    a, b = wheel_angles(setup, 1.0)
    return 360.0 / setup["steering"]["rack_per_rev"] / (abs(a + b) / 2)


def kingpin_moment(c: Corner, rack: float, fx: float, fy: float, fz: float, mz: float = 0.0,
                   travel: float = 0.0) -> float:
    s = c.solve(travel, rack)
    k = (s.ubj - s.lbj) / np.linalg.norm(s.ubj - s.lbj)
    arm = (s.contact - s.lbj) / 1000.0
    return float(np.cross(arm, np.array([fx, fy, fz])) @ k + mz * k[2])


def rack_gain(c: Corner, rack: float, travel: float = 0.0, h: float = 0.25) -> float:
    a, b = c.solve(travel, rack - h).toe, c.solve(travel, rack + h).toe
    return math.radians((a - b) / (2 * h)) * 1000.0


def effort(setup: dict, mean: float, left: tuple, right: tuple) -> dict:
    c = kinematics.corner(setup, "front")
    rack = math.copysign(rack_for(setup, abs(mean)), mean) if mean else 0.0
    rack *= math.copysign(1.0, wheel_angles(setup, 1.0)[0])

    def turned(load, side_rack, mirror):
        fx, fy, fz, mz = load
        turn = math.radians(c.solve().toe - c.solve(0.0, side_rack).toe)
        fy, mz = fy * mirror, mz * mirror
        return (fx * math.cos(turn) - fy * math.sin(turn), fx * math.sin(turn) + fy * math.cos(turn), fz, mz)

    ml = kingpin_moment(c, rack, *turned(left, rack, 1))
    mr = -kingpin_moment(c, -rack, *turned(right, -rack, -1))
    force = ml * rack_gain(c, rack) + mr * rack_gain(c, -rack)
    per_rad = setup["steering"]["rack_per_rev"] / 1000.0 / (2 * math.pi)
    torque = abs(force) * per_rad + setup["steering"]["column_friction"]
    return {"rack_force": abs(force), "torque": torque, "hand_force": torque / (setup["steering"]["wheel_radius"] / 1000.0),
            "moment_left": ml, "moment_right": mr}


def kickback(setup: dict, fx: float = -800.0) -> dict:
    c = kinematics.corner(setup, "front")
    m = kingpin_moment(c, 0.0, fx, 0.0, 0.0)
    force = abs(m * rack_gain(c, 0.0))
    torque = force * setup["steering"]["rack_per_rev"] / 1000.0 / (2 * math.pi)
    return {"moment": abs(m), "rack_force": force, "torque": torque,
            "hand_force": torque / (setup["steering"]["wheel_radius"] / 1000.0)}

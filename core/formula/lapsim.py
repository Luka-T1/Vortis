from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import numpy as np

from core.formula import tire
from core.formula.setup import DATA, SetupError
from core.formula.vehicle import G, Car, skidpad


@dataclass
class Track:
    name: str
    s: np.ndarray
    k: np.ndarray
    closed: bool = True

    @property
    def length(self) -> float:
        return float(self.s[-1])


@dataclass
class Limits:
    lateral: Callable[[float], float]
    drive: Callable[[float], float]
    brake: Callable[[float], float]
    drag: Callable[[float], float]


def from_segments(segments, name="track", ds: float = 0.5, closed: bool = True) -> Track:
    edges, curv, pos = [], [], 0.0
    for length, radius in segments:
        if length <= 0:
            raise SetupError("segment lengths must be positive")
        edges.append(pos + length)
        curv.append(0.0 if radius == 0 else 1 / radius)
        pos += length
    if not 5 < pos < 50000:
        raise SetupError("the track must be between 5 m and 50 km long")
    n = max(10, int(round(pos / ds)))
    s = np.linspace(0, pos, n + 1)
    idx = np.minimum(np.searchsorted(edges, s, side="right"), len(edges) - 1)
    return Track(name, s, np.array(curv)[idx], closed)


def from_xy(x, y, name="track", ds: float = 0.5) -> Track:
    p = np.column_stack((x, y)).astype(float)
    keep = np.r_[True, np.hypot(*np.diff(p, axis=0).T) > 1e-6]
    p = p[keep]
    if len(p) < 5:
        raise SetupError("the track needs at least five points")
    closed = bool(np.hypot(*(p[0] - p[-1])) < 10)
    if closed and np.hypot(*(p[0] - p[-1])) > 1e-6:
        p = np.vstack((p, p[0]))
    from scipy.interpolate import CubicSpline

    d = np.r_[0, np.cumsum(np.hypot(*np.diff(p, axis=0).T))]
    if closed:
        p[-1] = p[0]
    f = CubicSpline(d, p, bc_type="periodic" if closed else "not-a-knot")
    s = np.linspace(0, d[-1], max(10, int(round(d[-1] / ds))) + 1)
    (dx, dy), (ax, ay) = f(s, 1).T, f(s, 2).T
    speed = np.hypot(dx, dy)
    arc = np.r_[0, np.cumsum((speed[1:] + speed[:-1]) / 2 * np.diff(s))]
    return Track(name, arc, (dx * ay - dy * ax) / speed ** 3, closed)


def load_track(path: Path | str) -> Track:
    p = Path(path)
    try:
        text = p.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError) as e:
        raise SetupError(f"cannot read the track {p.name}: {e}") from None
    sep = ";" if text.count(";") > text.count(",") else ","
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=sep) if r and any(c.strip() for c in r)]
    if len(rows) < 2:
        raise SetupError("the track file is empty")
    head = [c.strip().lower() for c in rows[0]]
    try:
        data = np.array([[float(c.replace(",", ".")) for c in r[:len(head)]] for r in rows[1:]])
    except ValueError:
        raise SetupError("the track file has a value that is not a number") from None
    if data.ndim != 2 or not np.all(np.isfinite(data)):
        raise SetupError("the track file has uneven rows or values that are not finite")

    def col(*names):
        return next((data[:, i] for i, h in enumerate(head) if h in names), None)

    x, y = col("x", "x_m"), col("y", "y_m")
    if x is not None and y is not None:
        return from_xy(x, y, p.stem)
    length, radius, curvature = col("length_m", "length"), col("radius_m", "radius"), col("curvature", "curvature_1pm")
    if length is not None and radius is not None:
        return from_segments(list(zip(length, radius)), p.stem)
    if length is not None and curvature is not None:
        return from_segments([(a, 1 / b if b else 0.0) for a, b in zip(length, curvature)], p.stem)
    raise SetupError("the track needs the columns length_m and radius_m, or x and y")


def limits(car: Car) -> Limits:
    speeds = [7.0, 13.0, 20.0, 28.0]
    lat = [car.limit(speed=v).ay for v in speeds]
    v = car.setup["vehicle"]
    share = {"rear": car.a / car.L, "front": car.b / car.L, "all": 1.0}[v["drive"]]
    sign = {"rear": 1, "front": -1, "all": 0}[v["drive"]]

    def lateral(speed):
        return float(np.interp(speed, speeds, lat))

    def grip(fz):
        return tire.mu(car.t, fz, "x")

    def drive(speed):
        df = car.downforce(speed)
        aero = {"rear": 1 - car.aero_f, "front": car.aero_f, "all": 1.0}[v["drive"]]
        load = car.m * G * share + df * aero
        wheels = 4 if v["drive"] == "all" else 2
        f = 0.0
        for _ in range(6):
            fz = load + sign * f * car.h / car.L
            f = grip(fz / wheels) * fz
        power = v["power_kw"] * 1000 * v["efficiency"] / max(speed, 1.0)
        return min(f, power) / car.m

    def brake(speed):
        fz = car.m * G + car.downforce(speed)
        return grip(fz / 4) * fz / car.m

    return Limits(lateral, drive, brake, lambda q: car.drag(q) / car.m)


def simulate(track: Track, lim: Limits, start: float | None = None, vmax: float = 45.0) -> dict:
    s, k = track.s, np.abs(track.k)
    n = len(s)
    v = np.full(n, float(vmax))
    for i in range(n):
        if k[i] > 1e-6:
            q = vmax
            for _ in range(40):
                new = min(vmax, math.sqrt(lim.lateral(q) / k[i]))
                if abs(new - q) < 1e-6:
                    break
                q = (q + new) / 2
            v[i] = q
    cap = v.copy()

    def room(speed, curve):
        use = speed * speed * curve / max(1e-6, lim.lateral(speed))
        return math.sqrt(max(0.0, 1 - min(1.0, use) ** 2))

    laps = 2 if track.closed and start is None else 1
    if start is not None:
        v[0] = min(v[0], start)
    for _ in range(laps):
        for i in range(n - 1):
            a = lim.drive(v[i]) * room(v[i], k[i]) - lim.drag(v[i])
            v[i + 1] = min(cap[i + 1], v[i + 1], math.sqrt(max(0.01, v[i] ** 2 + 2 * a * (s[i + 1] - s[i]))))
        if laps == 2:
            v[0] = min(v[0], v[-1])
    for _ in range(laps):
        for i in range(n - 1, 0, -1):
            a = lim.brake(v[i]) * room(v[i], k[i]) + lim.drag(v[i])
            v[i - 1] = min(v[i - 1], math.sqrt(v[i] ** 2 + 2 * a * (s[i] - s[i - 1])))
        if laps == 2:
            v[-1] = min(v[-1], v[0])
    ds = np.diff(s)
    pair = np.maximum(v[1:] + v[:-1], 1e-6)
    t = np.r_[0, np.cumsum(2 * ds / pair)]
    ax = np.r_[(v[1:] ** 2 - v[:-1] ** 2) / (2 * ds), 0.0]
    return {"track": track.name, "time": float(t[-1]), "length": track.length, "s": s, "v": v, "t": t,
            "ax": ax, "ay": v ** 2 * track.k, "vmax": float(v.max()), "vmin": float(v.min()),
            "mean": track.length / float(t[-1])}


def acceleration(car: Car, distance: float = 75.0) -> dict:
    track = from_segments([(distance, 0)], "acceleration", 0.1, closed=False)
    return simulate(track, limits(car), start=0.0)


def autocross(car: Car, track: Track | None = None) -> dict:
    return simulate(track or load_track(DATA / "autocross.csv"), limits(car))


def endurance(car: Car, track: Track | None = None, distance: float = 22000.0, pace: float = 0.92) -> dict:
    one = autocross(car, track)
    laps = max(1, round(distance / one["length"]))
    v, ax = one["v"] * pace, one["ax"] * pace * pace
    ds = np.diff(one["s"], append=one["s"][-1])
    push = np.maximum(0.0, car.m * ax + np.array([car.drag(q) for q in v]))
    energy = float(np.sum(push * ds)) / car.setup["vehicle"]["efficiency"] / 3.6e6
    return {"track": one["track"], "laps": laps, "lap_time": one["time"] / pace, "time": laps * one["time"] / pace,
            "distance": laps * one["length"], "energy_kwh": energy * laps}


def event(setup: dict, name: str, track: Track | None = None) -> dict:
    car = Car(setup)
    if name == "acceleration":
        return acceleration(car)
    if name == "skidpad":
        return skidpad(car)
    if name == "autocross":
        return autocross(car, track)
    if name == "endurance":
        return endurance(car, track)
    raise SetupError("the event must be acceleration, skidpad, autocross or endurance")

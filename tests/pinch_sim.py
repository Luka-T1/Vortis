"""Deterministic synthetic hands for the pinch tests and scripts/pinch_bench.py.

A 21-point hand in palm units is posed between four shapes (open, relaxed,
pinch, fist), tilted, scaled by perspective, placed so the thumb-index midpoint
lands on a wanted pointer path, and sampled at 10, 15 or 30 fps with landmark
jitter (more in depth), hand tremor, drift, frame time jitter and rare glitches.

Nothing here knows the thresholds: a scenario says only what the user does and
what they meant, and the answer comes from running the real code on it.
"""
from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

import numpy as np

OPEN = np.array([
    (0, 0, 0), (-.28, .18, .02), (-.50, .42, .06), (-.68, .62, .08), (-.82, .80, .10),
    (-.30, .95, 0), (-.33, 1.30, 0), (-.35, 1.55, 0), (-.36, 1.78, 0),
    (0, 1.0, 0), (0, 1.38, 0), (0, 1.64, 0), (0, 1.88, 0),
    (.27, .95, 0), (.30, 1.30, 0), (.32, 1.54, 0), (.33, 1.74, 0),
    (.50, .85, 0), (.55, 1.12, 0), (.58, 1.30, 0), (.60, 1.46, 0)], float)
RELAX = np.array([
    (0, 0, 0), (-.28, .18, .03), (-.48, .40, .12), (-.58, .70, .22), (-.50, .98, .30),
    (-.30, .95, 0), (-.36, 1.28, .08), (-.38, 1.40, .20), (-.40, 1.40, .28),
    (0, 1.0, 0), (0, 1.32, .10), (0, 1.40, .24), (0, 1.34, .34),
    (.27, .95, 0), (.30, 1.26, .10), (.31, 1.34, .26), (.31, 1.26, .36),
    (.50, .85, 0), (.55, 1.10, .10), (.57, 1.18, .24), (.57, 1.10, .32)], float)
PINCH = np.array([
    (0, 0, 0), (-.28, .18, .03), (-.48, .40, .12), (-.60, .66, .24), (-.55, 1.0, .42),
    (-.30, .95, 0), (-.40, 1.22, .10), (-.50, 1.26, .28), (-.55, 1.12, .42),
    (0, 1.0, 0), (0, 1.30, .12), (0, 1.40, .30), (0, 1.32, .44),
    (.27, .95, 0), (.30, 1.25, .14), (.31, 1.32, .32), (.31, 1.22, .45),
    (.50, .85, 0), (.55, 1.08, .12), (.57, 1.14, .28), (.57, 1.06, .40)], float)
FIST = np.array([
    (0, 0, 0), (-.26, .16, .04), (-.42, .34, .14), (-.42, .58, .26), (-.36, .88, .40),
    (-.30, .95, 0), (-.36, 1.15, .18), (-.36, 1.02, .42), (-.34, .80, .40),
    (0, 1.0, 0), (0, 1.18, .20), (0, 1.02, .44), (0, .80, .42),
    (.27, .95, 0), (.30, 1.12, .20), (.30, .98, .42), (.30, .78, .40),
    (.50, .85, 0), (.55, 1.0, .18), (.55, .88, .38), (.54, .72, .36)], float)

FPS = (10, 15, 30)
W, H = 1600.0, 900.0
MENU = ("CAMERA", "HOLO", "VIEW", "MEMORY", "WEATHER", "AGENDA", "MUSIC", "NOTES")
RING = 100.0


def to_unit(x: float, y: float) -> tuple:
    return (min(max((x - 0.15) / 0.7, 0.0), 1.0), min(max((y - 0.12) / 0.62, 0.0), 1.0))


def from_unit(ux: float, uy: float) -> tuple:
    return ux * 0.7 + 0.15, uy * 0.62 + 0.12


def smooth(x: float) -> float:
    x = min(max(x, 0.0), 1.0)
    return x * x * (3 - 2 * x)


class Track:
    """Piecewise smoothstep through (time, value) knots; value may be a tuple."""

    def __init__(self, knots, ease=True):
        self.k = sorted(knots, key=lambda p: p[0])
        self.ease = ease

    def __call__(self, t):
        k = self.k
        if t <= k[0][0]:
            return k[0][1]
        for (t0, v0), (t1, v1) in zip(k, k[1:]):
            if t <= t1:
                u = (t - t0) / max(1e-9, t1 - t0)
                u = smooth(u) if self.ease else u
                if isinstance(v0, tuple):
                    return tuple(a + (b - a) * u for a, b in zip(v0, v1))
                return v0 + (v1 - v0) * u
        return k[-1][1]


@dataclass
class Person:
    """How one synthetic user's hand differs from another's."""
    scale: float = 0.115
    gap: float = 0.2
    index_lift: float = 0.0
    yaw: float = 0.0
    pitch: float = 0.0
    roll: float = 0.0
    xy: float = 0.0016
    z_ratio: float = 2.5
    tremor: float = 0.0014
    tremor_hz: float = 9.0
    glitch: float = 0.003
    jitter_t: float = 0.08
    relax_open: float = 0.5

    @classmethod
    def draw(cls, rng: random.Random) -> "Person":
        return cls(scale=rng.uniform(0.09, 0.14), gap=rng.uniform(0.14, 0.30), index_lift=rng.uniform(-0.05, 0.14),
                   yaw=math.radians(rng.uniform(-25, 25)), pitch=math.radians(rng.uniform(-20, 20)),
                   roll=math.radians(rng.uniform(-25, 25)), xy=rng.uniform(0.0012, 0.0024),
                   z_ratio=rng.uniform(2.0, 3.0), tremor=rng.uniform(0.0008, 0.0022),
                   tremor_hz=rng.uniform(7.0, 11.0), glitch=rng.uniform(0.0, 0.006),
                   jitter_t=rng.uniform(0.0, 0.12), relax_open=rng.uniform(0.8, 1.0))


def person_poses(p: Person):
    cached = p.__dict__.get("_c")
    if cached is not None:
        return cached
    pinch = PINCH.copy()
    pinch[8, 1] += p.index_lift
    pinch[7, 1] += p.index_lift * 0.5
    g = np.array([-0.5, -0.3, -0.8])
    pinch[4] = pinch[8] + g / np.linalg.norm(g) * p.gap
    relax = RELAX.copy()
    p.__dict__["_c"] = (pinch, relax)
    return pinch, relax


def pose(person: Person, a: float, f: float = 0.0, r: float = 0.0) -> np.ndarray:
    """a: 0 open .. 1 touching, f: 0 .. 1 fist, r: 0 open .. 1 relaxed."""
    pinch, relax = person_poses(person)
    base = OPEN + (relax - OPEN) * r
    base = base + (pinch - base) * a
    return base + (FIST - base) * f


def rot(yaw, pitch, roll):
    cy, sy, cp, sp, cr, sr = math.cos(yaw), math.sin(yaw), math.cos(pitch), math.sin(pitch), math.cos(roll), math.sin(roll)
    ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    rx = np.array([[1, 0, 0], [0, cp, -sp], [0, sp, cp]])
    rz = np.array([[cr, -sr, 0], [sr, cr, 0], [0, 0, 1]])
    return rz @ rx @ ry


def project(local: np.ndarray, person: Person, centre: tuple, scale: float) -> np.ndarray:
    """Local hand points to image x, y, z the way the service reports them."""
    r = person.__dict__.get("_r")
    if r is None:
        r = person.__dict__["_r"] = rot(person.yaw, person.pitch, person.roll)
    p = local @ r.T
    persp = 1.0 / (1.0 - 0.12 * p[:, 2])
    x = centre[0] + scale * p[:, 0] * persp
    y = centre[1] - scale * p[:, 1] * persp
    z = scale * p[:, 2]
    return np.stack([x, y, z], axis=1)


@dataclass
class Run:
    name: str
    fps: int
    seed: int
    frames: list = field(default_factory=list)
    intent: str = "none"
    item: int = -1
    t_open: float = 0.0
    press_at: tuple = (0.5, 0.5)
    target: tuple = (0.5, 0.5)
    note: str = ""


def item_target(press_unit: tuple, item: int, radius: float = RING) -> tuple:
    a = (item + 0.5) * 2 * math.pi / len(MENU)
    return (press_unit[0] + radius * math.sin(a) / W, press_unit[1] - radius * math.cos(a) / H)


def mid_local(person: Person, a: float, f: float = 0.0, r: float = 0.0) -> np.ndarray:
    pts = pose(person, a, f, r)
    r3 = rot(person.yaw, person.pitch, person.roll)
    q = (pts @ r3.T)
    return (q[4] + q[8]) / 2


def synthesize(name: str, fps: int, seed: int, person: Person, rng: random.Random, *, a, f=None, r=None, pos,
               visible=None, label=None, side=None, teleport=None, duration: float, scale_fn=None,
               tremor_gain=1.0) -> list:
    """Sample the timelines into noisy frames [(t, landmarks or None, label, score, side)]."""
    f = f or (lambda t: 0.0)
    r = r or (lambda t: 0.0)
    visible = visible or (lambda t: True)
    label = label or (lambda t: ("None", 0.0))
    side = side or (lambda t: "Right")
    frames = []
    dt = 1.0 / fps
    t = 0.0
    ph = [rng.uniform(0, 6.28) for _ in range(8)]
    drift = np.zeros(3)
    nrng = np.random.default_rng(rng.randrange(1 << 30))
    sig = np.array([person.xy, person.xy, person.xy * person.z_ratio])
    r3 = rot(person.yaw, person.pitch, person.roll)
    ref_cache = {}
    while t < duration:
        tt = t + rng.uniform(-person.jitter_t, person.jitter_t) * dt if t > 0 else 0.0
        if not visible(tt):
            frames.append((round(tt, 5), None, "None", 0.0, ""))
            t += dt
            continue
        av, fv, rv = a(tt), f(tt), r(tt)
        local = pose(person, av, fv, rv)
        ul = np.asarray(pos(tt), float)
        sc = person.scale * (scale_fn(tt) if scale_fn else 1.0)
        ix, iy = from_unit(ul[0], ul[1])
        ref = ref_cache.get(sc)
        if ref is None:
            ref = ref_cache[sc] = project(pose(person, 1.0), person, (0.0, 0.0), sc)
        centre = (ix - (ref[4][0] + ref[8][0]) / 2, iy - (ref[4][1] + ref[8][1]) / 2)
        if teleport and tt >= teleport[0]:
            centre = (centre[0] + teleport[1][0], centre[1] + teleport[1][1])
        pts = project(local, person, centre, sc)
        drift += np.array([rng.gauss(0, 0.00025), rng.gauss(0, 0.00025), 0.0])
        trem = person.tremor * tremor_gain
        w = 2 * math.pi * person.tremor_hz
        hand_t = np.array([math.sin(w * tt + ph[0]), math.sin(w * tt + ph[1]), math.sin(w * tt + ph[2]) * 0.5]) * trem
        pts = pts + hand_t + drift
        fing = np.array([math.sin(w * 1.3 * tt + ph[3]), math.sin(w * 1.3 * tt + ph[4]), 0.0]) * trem * 0.8
        pts[4] += fing
        pts[8] -= fing
        pts = pts + nrng.normal(size=(21, 3)) * sig
        if rng.random() < person.glitch:
            k = rng.randrange(21)
            pts[k] += np.array([rng.gauss(0, 0.02), rng.gauss(0, 0.02), rng.gauss(0, 0.04)])
        lab, score = label(tt)
        frames.append((round(tt, 5), [tuple(map(float, p)) for p in pts], lab, score, side(tt)))
        t += dt
    return frames


def true_ratio(person: Person, a: float, f=0.0, r=0.0) -> float:
    pts = pose(person, a, f, r)
    d = pts[4] - pts[8]
    d[2] *= 0.6
    palm = 0.5 * (np.linalg.norm(pts[0] - pts[9]) + 1.25 * np.linalg.norm(pts[5] - pts[17]))
    return float(np.linalg.norm(d) / palm)


def a_for_ratio(person: Person, ratio: float) -> float:
    lo, hi = 0.0, 1.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if true_ratio(person, mid) > ratio:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def time_at_ratio(person: Person, a_track, t0: float, t1: float, level: float = 0.5) -> float:
    """First time in [t0, t1] the noise-free thumb-index ratio crosses `level` going up."""
    n = 120
    for i in range(n + 1):
        t = t0 + (t1 - t0) * i / n
        if true_ratio(person, a_track(t)) >= level:
            return t
    return t1


def _lab(person_rng, kind, rate=1.0):
    def fn(t):
        if kind == "open":
            return ("Open_Palm", 0.9) if person_rng.random() < 0.7 else ("None", 0.0)
        if kind == "fist":
            return ("Closed_Fist", 0.9) if person_rng.random() < 0.85 else ("None", 0.0)
        if kind == "pinch":
            x = person_rng.random()
            return ("Pointing_Up", 0.6) if x < 0.1 else ("Closed_Fist", 0.75) if x < 0.14 else ("None", 0.0)
        return ("None", 0.0)
    return fn


def build(name: str, fps: int, seed: int, item: int = 0, mode: str = "hud") -> Run:
    rng = random.Random(f"{name}:{fps}:{seed}:{item}")
    person = Person.draw(rng)
    press = (0.5 + rng.uniform(-0.18, 0.18), 0.5 + rng.uniform(-0.12, 0.12))
    start = (press[0] + rng.uniform(-0.05, 0.05), press[1] + rng.uniform(-0.05, 0.05))
    run = Run(name, fps, seed, item=item, press_at=press)
    t0 = 0.6 + rng.uniform(0, 0.2)
    close = rng.uniform(0.10, 0.22)
    opn = rng.uniform(0.10, 0.22)
    move = rng.uniform(0.4, 0.8)
    dwell = rng.uniform(0.45, 0.7)
    tail = 0.7
    target = item_target(press, item) if item >= 0 else press

    def pinch_move_release(target_pt, intent, *, slow=1.0, tap=False, lost=None, hold_extra=0.0, open_drift=(0, 0),
                           fist_at=None):
        tc0 = t0
        tc1 = tc0 + close * slow
        hold = (0.0 if tap else (0.12 + move + dwell)) + hold_extra
        to0 = tc1 + hold
        to1 = to0 + opn * slow
        end = to1 + tail
        a = Track([(0, 0.0), (tc0, 0.0), (tc1, 1.0), (to0, 1.0), (to1, 0.0), (end, 0.0)])
        mv0, mv1 = tc1 + 0.12, tc1 + 0.12 + move
        pos_t = Track([(0, start), (max(0.25, tc0 - 0.3), press), (mv0, press), (mv1, target_pt), (to0, target_pt),
                       (to1, (target_pt[0] + open_drift[0], target_pt[1] + open_drift[1])), (end, target_pt)]
                      if not tap else [(0, start), (max(0.25, tc0 - 0.3), press), (end, press)])
        vis = (lambda t: not any(x0 <= t < x1 for x0, x1 in lost)) if lost else None
        lab = lambda t: ((("Open_Palm", 0.9) if rng.random() < 0.6 else ("None", 0.0)) if t < tc0 or t > to1 + 0.2
                         else ("None", 0.0) if rng.random() < 0.85 else ("Pointing_Up", 0.6))
        run.frames = synthesize(name, fps, seed, person, rng, a=a, pos=pos_t, visible=vis, label=lab,
                                duration=end)
        run.intent = intent
        run.t_open = time_at_ratio(person, a, to0, to1)
        run.target = target_pt
        return a, to0, to1, end, tc1

    if name == "pinch_item":
        pinch_move_release(target, f"item:{item}")
    elif name == "pinch_item_slow":
        pinch_move_release(target, f"item:{item}", slow=2.8)
    elif name == "pinch_outside":
        far = (min(max(press[0] + 0.28 * (1 if press[0] < 0.5 else -1), 0.05), 0.95), press[1])
        pinch_move_release(far, "none")
    elif name == "pinch_centre":
        pinch_move_release(press, "none")
    elif name == "quick_tap":
        pinch_move_release(press, "click" if mode == "desktop" else "none", tap=True)
        tc1 = t0 + close
        a = Track([(0, 0.0), (t0, 0.0), (t0 + 0.08, 1.0), (t0 + 0.08 + 0.16, 1.0), (t0 + 0.08 + 0.16 + 0.08, 0.0),
                   (t0 + 1.3, 0.0)])
        pos_t = Track([(0, start), (max(0.25, t0 - 0.3), press), (t0 + 1.3, press)])
        run.frames = synthesize(name, fps, seed, person, rng, a=a, pos=pos_t, duration=t0 + 1.3)
        run.t_open = time_at_ratio(person, a, t0 + 0.24, t0 + 0.32)
    elif name == "blip":
        a = Track([(0, 0.0), (t0, 0.0), (t0 + 0.03, 1.0), (t0 + 0.03 + 0.04, 1.0), (t0 + 0.1, 0.0), (t0 + 1.2, 0.0)])
        pos_t = Track([(0, start), (t0 + 1.2, start)])
        run.frames = synthesize(name, fps, seed, person, rng, a=a, pos=pos_t, duration=t0 + 1.2)
        run.intent = "none"
    elif name == "lost_brief":
        tc1 = t0 + close
        hold_start = tc1 + 0.12 + move + dwell
        lost = [(hold_start - 0.15, hold_start - 0.15 + 0.07)]
        pinch_move_release(target, f"item:{item}", lost=lost)
    elif name == "lost_long":
        tc1 = t0 + close
        hold_start = tc1 + 0.12 + move + dwell
        lost = [(hold_start - 0.35, hold_start - 0.35 + 0.55)]
        pinch_move_release(target, "none", lost=lost)
    elif name == "lost_at_release":
        tc1 = t0 + close
        hold_start = tc1 + 0.12 + move + dwell
        lost = [(hold_start - 0.02, hold_start + 0.8)]
        pinch_move_release(target, "none", lost=lost)
    elif name == "open_shift":
        pinch_move_release(target, f"item:{item}", open_drift=(rng.choice((-1, 1)) * 0.012, rng.choice((-1, 1)) * 0.008))
    elif name == "teleport":
        a, to0, to1, end, tc1 = pinch_move_release(target, "none")
        tj = tc1 + 0.12 + move * 0.6
        run.frames = synthesize(name, fps, seed, person, rng, a=Track([(0, 0.0), (t0, 0.0), (t0 + close, 1.0), (to0, 1.0), (to1, 0.0), (end, 0.0)]),
                                pos=Track([(0, start), (t0, start), (t0 + close, press), (tj, press), (to0, target), (end, target)]),
                                teleport=(tj, (0.22, 0.14)), duration=end)
    elif name == "other_hand":
        a, to0, to1, end, tc1 = pinch_move_release(target, "none")
        tj = tc1 + 0.12 + move * 0.6
        a2 = Track([(0, 0.0), (t0, 0.0), (t0 + close, 1.0), (to0, 1.0), (to1, 0.0), (end, 0.0)])
        run.frames = synthesize(name, fps, seed, person, rng, a=a2,
                                pos=Track([(0, start), (t0, start), (t0 + close, press), (tj, press), (to0, target), (end, target)]),
                                side=lambda t: "Right" if t < tj else "Left", duration=end)
    elif name == "fist_thumb":
        end = 2.0
        f = Track([(0, 0.0), (0.4, 0.0), (0.7, 1.0), (end - 0.4, 1.0), (end, 0.0)])
        pos_t = Track([(0, start), (end, (start[0] + 0.05, start[1] + 0.03))])
        run.frames = synthesize(name, fps, seed, person, rng, a=lambda t: 0.0, f=f, pos=pos_t, duration=end,
                                label=lambda t: ("Closed_Fist", 0.9) if 0.7 < t < end - 0.4 and rng.random() < 0.85 else ("None", 0.0))
        run.intent = "none"
    elif name == "fist_during_pinch":
        tc1 = t0 + close
        t_f = tc1 + 0.5
        a = Track([(0, 0.0), (t0, 0.0), (tc1, 1.0), (t_f + 0.8, 1.0), (t_f + 1.0, 0.0), (t_f + 1.8, 0.0)])
        f = Track([(0, 0.0), (t_f, 0.0), (t_f + 0.15, 1.0), (t_f + 0.8, 1.0), (t_f + 1.0, 0.0)])
        pos_t = Track([(0, start), (t0, start), (tc1, press), (t_f + 1.8, press)])
        run.frames = synthesize(name, fps, seed, person, rng, a=a, f=f, pos=pos_t, duration=t_f + 1.8,
                                label=lambda t: ("Closed_Fist", 0.9) if t_f + 0.2 < t < t_f + 0.8 and rng.random() < 0.8 else ("None", 0.0))
        run.intent = "none"
    elif name == "resting":
        end = 3.0
        rr = Track([(0, 0.0), (0.5, person.relax_open), (end, person.relax_open)])
        pos_t = Track([(0, start), (end, (start[0] + 0.03, start[1] + 0.02))])
        run.frames = synthesize(name, fps, seed, person, rng, a=lambda t: 0.0, r=rr,
                                pos=pos_t, duration=end, tremor_gain=1.5)
        run.intent = "none"
    elif name == "wave":
        end = 3.0
        cx, cy = start
        pos_t = lambda t: np.array([cx + 0.25 * math.sin(2 * math.pi * 1.3 * t), cy + 0.05 * math.sin(2 * math.pi * 0.7 * t)])
        run.frames = synthesize(name, fps, seed, person, rng, a=lambda t: 0.0, pos=pos_t, duration=end,
                                label=lambda t: ("Open_Palm", 0.9))
        run.intent = "none"
    elif name == "tremor_edge_close":
        end = 3.0
        lo, hi = a_for_ratio(person, 0.50), a_for_ratio(person, 0.40)
        a = lambda t: (lo + hi) / 2 + (hi - lo) / 2 * math.sin(2 * math.pi * 2.2 * t)
        run.frames = synthesize(name, fps, seed, person, rng, a=a, pos=lambda t: np.array(start), duration=end, tremor_gain=2.0)
        run.intent = "none"
    elif name == "tremor_hold":
        tc1 = t0 + close
        to0 = tc1 + 0.12 + move + dwell
        to1 = to0 + opn
        end = to1 + tail
        base = Track([(0, 0.0), (t0, 0.0), (tc1, 0.93), (to0, 0.93), (to1, 0.0), (end, 0.0)])
        d0, d1 = tc1 + 0.35, to0 - 0.1
        env = lambda t: smooth((t - d0) / 0.2) * smooth((d1 - t) / 0.2)
        a_dip = 0.93 - a_for_ratio(person, 0.44)
        a = lambda t: base(t) - a_dip * env(t) * (0.5 + 0.5 * math.sin(2 * math.pi * 1.7 * t))
        a2 = lambda t: min(1.0, max(0.0, a(t)))
        pos_t = Track([(0, start), (t0, start), (tc1, press), (tc1 + 0.12, press), (tc1 + 0.12 + move, target), (to1 + 0.2, target), (end, target)])
        run.frames = synthesize(name, fps, seed, person, rng, a=a2, pos=pos_t, duration=end, tremor_gain=2.0)
        run.intent = f"item:{item}"
        run.t_open = time_at_ratio(person, base, to0, to1)
        run.target = target
    else:
        raise ValueError(name)
    return run


SCENARIOS_HUD = ("pinch_item", "pinch_item_slow", "pinch_outside", "pinch_centre", "quick_tap", "blip", "lost_brief",
                 "lost_long", "lost_at_release", "open_shift", "teleport", "other_hand", "fist_thumb",
                 "fist_during_pinch", "resting", "wave", "tremor_edge_close", "tremor_hold")
ITEM_SCENARIOS = {"pinch_item", "pinch_item_slow", "lost_brief", "open_shift", "tremor_hold"}
TUNING_SEEDS = tuple(range(0, 6))
HELD_OUT_SEEDS = tuple(range(2000, 2012))


def cases(seeds, fps_list=FPS, mode="hud"):
    for name in SCENARIOS_HUD:
        for fps in fps_list:
            for seed in seeds:
                for item in (range(len(MENU)) if name in ITEM_SCENARIOS else (0,)):
                    yield name, fps, seed, item


STILL = Person(yaw=0.0, pitch=0.0, roll=0.0, gap=0.2, index_lift=0.05)


def still(a: float = 0.0, f: float = 0.0, cx: float = 0.5, cy: float = 0.5, scale: float = 0.1, r: float = 0.0) -> list:
    """One noise-free hand as landmark tuples, for plain unit tests."""
    pts = project(pose(STILL, a, f, r), STILL, (cx, cy), scale)
    return [tuple(map(float, p)) for p in pts]


def feed_run(router, frames, t0: float = 0.0, dt: float = 1 / 30, label: str = "None", score: float = 0.0,
             side: str = "Right"):
    """Feed a list of landmark sets (or None for no hand) at a steady rate; returns the last time used."""
    t = t0
    for lm in frames:
        router.feed([] if lm is None else [(lm, label, score, side)], t)
        t += dt
    return t

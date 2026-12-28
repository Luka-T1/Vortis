"""Pinch state machine: turns hand landmarks into press, hold, release and cancel.

Pure and deterministic: no clock, no camera, no mouse. Feed it one hand per
frame with the frame time and it answers with an `Out`. Releasing a pinch is the
click, so everything here is about deciding that a release is real:

* two thresholds (hysteresis) on the thumb-index distance in palm sizes,
* every change must hold for a number of frames and a number of milliseconds,
  so the answer is the same at 10 and 30 fps,
* a fist, or an index finger that is not reaching, is never a pinch, and a fist
  formed while pinching cancels it,
* tracking loss, a second hand, another hand or a teleport cancel and never
  release,
* the pointer is frozen while the fingers open, and the release happens where
  the pointer was before they began to, because opening moves it.

Thresholds live in config/pinch.yaml, every one with its reason.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Callable, Optional

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config" / "pinch.yaml"


@dataclass(frozen=True)
class PinchConfig:
    close_ratio: float = 0.34
    open_ratio: float = 0.50
    guard_ratio: float = 0.42
    arm_ratio: float = 0.45
    close_confirm_ms: float = 60.0
    close_confirm_frames: int = 2
    open_confirm_ms: float = 60.0
    open_confirm_frames: int = 2
    min_pinch_ms: float = 100.0
    reach_min: float = 1.12
    fist_label_score: float = 0.7
    fist_label_reach: float = 1.55
    fist_cancel_ms: float = 60.0
    fist_cancel_frames: int = 2
    dropout_ms: float = 150.0
    jump_palms: float = 1.5
    jump_palms_per_s: float = 20.0
    size_change: float = 0.45
    z_weight: float = 0.6
    drag_distance: float = 0.03
    filter_min_cutoff: float = 1.2
    filter_beta: float = 3.0
    filter_d_cutoff: float = 1.0


BOUNDS = {
    "close_ratio": (0.1, 0.6), "open_ratio": (0.2, 1.2), "guard_ratio": (0.1, 1.0),
    "arm_ratio": (0.2, 1.2),
    "close_confirm_ms": (0, 500), "close_confirm_frames": (1, 10),
    "open_confirm_ms": (0, 500), "open_confirm_frames": (1, 10),
    "min_pinch_ms": (0, 1000), "reach_min": (0.5, 2.0),
    "fist_label_score": (0.3, 1.0), "fist_label_reach": (0.5, 2.5),
    "fist_cancel_ms": (0, 1000), "fist_cancel_frames": (1, 10),
    "dropout_ms": (0, 2000), "jump_palms": (0.3, 10), "jump_palms_per_s": (1, 200),
    "size_change": (0.1, 3.0), "z_weight": (0.0, 1.5), "drag_distance": (0.005, 0.5),
    "filter_min_cutoff": (0.05, 20), "filter_beta": (0.0, 5), "filter_d_cutoff": (0.1, 20),
}


def _sane(c: PinchConfig) -> bool:
    return c.close_ratio < c.guard_ratio < c.open_ratio and c.close_ratio < c.arm_ratio <= c.open_ratio + 0.2


def load_config(path: Optional[Path] = None) -> PinchConfig:
    """The tracked file's values; any missing, wrong-typed or out-of-range value
    falls back to the default for that key, and an inconsistent set of
    thresholds falls back to all defaults."""
    base = PinchConfig()
    try:
        import yaml

        data = yaml.safe_load(Path(path or CONFIG_PATH).read_text(encoding="utf-8"))
    except Exception:
        return base
    if not isinstance(data, dict):
        return base
    values = {}
    for f in fields(PinchConfig):
        raw = data.get(f.name)
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or not math.isfinite(raw):
            continue
        lo, hi = BOUNDS[f.name]
        if lo <= raw <= hi:
            values[f.name] = int(raw) if isinstance(getattr(base, f.name), int) else float(raw)
    cfg = PinchConfig(**{**base.__dict__, **values})
    return cfg if _sane(cfg) else base


class OneEuro:
    def __init__(self, min_cutoff: float = 1.2, beta: float = 3.0, d_cutoff: float = 1.0):
        self.min_cutoff, self.beta, self.d_cutoff = min_cutoff, beta, d_cutoff
        self.x: Optional[float] = None
        self.dx = 0.0
        self.t = 0.0

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2 * math.pi * cutoff)
        return 1.0 / (1.0 + tau / dt)

    def __call__(self, x: float, t: float) -> float:
        if self.x is None:
            self.x, self.t = x, t
            return x
        dt = max(1e-3, t - self.t)
        self.t = t
        dx = (x - self.x) / dt
        a_d = self._alpha(self.d_cutoff, dt)
        self.dx = a_d * dx + (1 - a_d) * self.dx
        cutoff = self.min_cutoff + self.beta * abs(self.dx)
        a = self._alpha(cutoff, dt)
        self.x = a * x + (1 - a) * self.x
        return self.x

    def reset(self) -> None:
        self.x = None
        self.dx = 0.0


@dataclass
class Out:
    event: str = "none"
    down: bool = False
    x: float = 0.5
    y: float = 0.5
    ratio: float = 1.0
    reason: str = ""
    held_ms: float = 0.0
    hx: float = 0.5
    hy: float = 0.5


@dataclass(frozen=True)
class Features:
    ratio: float
    reach: float
    palm: float
    wrist: tuple
    mid: tuple
    centre: tuple = (0.0, 0.0)


def _d(a, b, zw: float = 0.0) -> float:
    dz = (a[2] - b[2]) * zw if len(a) > 2 and len(b) > 2 else 0.0
    return math.sqrt((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2 + dz * dz)


def squared(lm, aspect: float = 1.0) -> list:
    """Landmarks with both image axes in the same unit. MediaPipe gives x as a part
    of the picture width and y as a part of its height, so in a 16:9 picture the
    same finger measures 1.78 times longer upright than sideways."""
    if aspect == 1.0:
        return lm
    return [(p[0], p[1] / aspect, *p[2:]) for p in lm]


def features(lm, z_weight: float = 0.6, aspect: float = 1.0) -> Optional[Features]:
    """Thumb-index distance, index reach and hand size, all in palm sizes.

    The palm is the mean of wrist-to-middle-knuckle and 1.25 times the knuckle
    width, so a hand turned or tilted away shrinks both terms less than either
    alone. Depth counts for `z_weight`, being the least reliable axis."""
    if len(lm) < 21:
        return None
    zw = z_weight
    raw, lm = lm, squared(lm, aspect)
    palm = 0.5 * (_d(lm[0], lm[9], zw) + 1.25 * _d(lm[5], lm[17], zw))
    if palm < 1e-5:
        return None
    ratio = _d(lm[4], lm[8], zw) / palm
    reach = _d(lm[0], lm[8], zw) / palm
    mid = ((raw[4][0] + raw[8][0]) / 2, (raw[4][1] + raw[8][1]) / 2)
    centre = (sum(raw[i][0] for i in (0, 5, 9, 13, 17)) / 5, sum(raw[i][1] for i in (0, 5, 9, 13, 17)) / 5)
    return Features(ratio, reach, palm, (lm[0][0], lm[0][1]), mid, centre)


IDLE, CLOSING, HELD = "idle", "closing", "held"


class PinchMachine:
    def __init__(self, cfg: Optional[PinchConfig] = None,
                 project: Optional[Callable[[float, float], tuple]] = None):
        self.cfg = cfg or load_config()
        self.project = project or (lambda x, y: (x, y))
        c = self.cfg
        self._fx = OneEuro(c.filter_min_cutoff, c.filter_beta, c.filter_d_cutoff)
        self._fy = OneEuro(c.filter_min_cutoff, c.filter_beta, c.filter_d_cutoff)
        self._gx = OneEuro(c.filter_min_cutoff, c.filter_beta, c.filter_d_cutoff)
        self._gy = OneEuro(c.filter_min_cutoff, c.filter_beta, c.filter_d_cutoff)
        self.reset()

    def reset(self) -> None:
        self.state = IDLE
        self._armed = False
        self._seen: Optional[float] = None
        self._dt = 1 / 30
        self._prev: Optional[Features] = None
        self._side = ""
        self._pos = (0.5, 0.5)
        self._cs = 0.0
        self._cn = 0
        self._hold = (0.5, 0.5)
        self._os: Optional[float] = None
        self._on = 0
        self._fs: Optional[float] = None
        self._fn = 0
        self._fx.reset()
        self._fy.reset()
        self._gx.reset()
        self._gy.reset()
        self._h = (0.5, 0.5)

    @property
    def down(self) -> bool:
        return self.state == HELD

    def _out(self, event: str, x: float, y: float, ratio: float, reason: str = "", held: float = 0.0) -> Out:
        return Out(event, self.state == HELD, x, y, ratio, reason, held, *self._h)

    def _end(self, event: str, reason: str, t: float, ratio: float = 1.0) -> Out:
        held = max(0.0, (t - self._cs) * 1000.0) if self.state == HELD else 0.0
        x, y = self._hold if self.state == HELD else self._pos
        self.state = IDLE
        self._armed = False
        self._os, self._on, self._fs, self._fn = None, 0, None, 0
        return Out(event, False, x, y, ratio, reason, held, *self._h)

    def lost(self, t: float, hard: bool = False) -> Out:
        """No hand this frame. A pinch survives a dropout of `dropout_ms`; after
        that, or when the camera itself stalled (`hard`), it is cancelled."""
        c = self.cfg
        within = self._seen is not None and t - self._seen <= self._allow()
        if within and not hard:
            if self.state == HELD:
                return self._out("hold", self._hold[0], self._hold[1], 1.0)
            return Out("none", False, *self._pos, hx=self._h[0], hy=self._h[1])
        out = (self._end("cancel", "lost", t) if self.state == HELD
               else Out("none", False, *self._pos, hx=self._h[0], hy=self._h[1]))
        self.state = IDLE
        self._armed = False
        self._seen, self._prev, self._side = None, None, ""
        self._fx.reset()
        self._fy.reset()
        self._gx.reset()
        self._gy.reset()
        return out

    def _allow(self) -> float:
        c = self.cfg
        return c.dropout_ms / 1000.0 + self._dt

    def _jumped(self, f: Features, dt: float) -> bool:
        p = self._prev
        if p is None:
            return False
        size = max(f.palm, p.palm)
        moved = math.hypot(f.wrist[0] - p.wrist[0], f.wrist[1] - p.wrist[1]) / size
        limit = max(self.cfg.jump_palms, self.cfg.jump_palms_per_s * dt)
        grown = max(f.palm, p.palm) / max(1e-9, min(f.palm, p.palm)) - 1.0
        return moved > limit or grown > self.cfg.size_change

    def update(self, lm, label: str = "None", score: float = 0.0, t: float = 0.0,
               side: str = "", hands: int = 1, aspect: float = 1.0) -> Out:
        c = self.cfg
        f = features(lm, c.z_weight, aspect)
        if f is None:
            return self.lost(t)
        was_held = self.state == HELD
        dt = 0.0 if self._seen is None else max(1e-3, t - self._seen)
        gap = self._seen is not None and dt > self._allow()
        if self._seen is not None and 0 < dt < 0.3:
            self._dt = 0.8 * self._dt + 0.2 * dt
        if gap:
            self._seen = None
            self._prev = None
            self._fx.reset()
            self._fy.reset()
            self._gx.reset()
            self._gy.reset()
            if was_held:
                out = self._end("cancel", "lost", t, f.ratio)
                self._remember(f, side, t, *self._raw(f, t))
                return out
            self.state = IDLE
            self._armed = False
            dt = 0.0
        x, y = self._raw(f, t)
        jumped = self._jumped(f, dt) if dt else False
        side_changed = bool(side and self._side and side != self._side)
        fist = f.reach < c.reach_min or (label == "Closed_Fist" and score >= c.fist_label_score
                                         and f.reach < c.fist_label_reach)
        prev_pos = self._pos
        self._pos = (x, y)
        if jumped or side_changed:
            self._fx.reset()
            self._fy.reset()
            self._gx.reset()
            self._gy.reset()
            x, y = self._raw(f, t)
            self._pos = (x, y)
            if was_held:
                out = self._end("cancel", "jump" if jumped else "hand", t, f.ratio)
                self._remember(f, side, t, x, y)
                return out
            self.state = IDLE
            self._armed = False
        if hands > 1:
            self._armed = False
            if was_held:
                out = self._end("cancel", "hands", t, f.ratio)
                self._remember(f, side, t, x, y)
                return out
            self.state = IDLE
        out = self._step(f, fist, x, y, t, hands)
        self._remember(f, side, t, x, y)
        return out

    def _raw(self, f: Features, t: float) -> tuple:
        px, py = self.project(f.mid[0], f.mid[1])
        gx, gy = self.project(f.centre[0], f.centre[1])
        self._h = (self._gx(gx, t), self._gy(gy, t))
        return self._fx(px, t), self._fy(py, t)

    def _remember(self, f: Features, side: str, t: float, x: float, y: float) -> None:
        self._prev, self._seen = f, t
        if side:
            self._side = side
        self._pos = (x, y)

    def _step(self, f: Features, fist: bool, x: float, y: float, t: float, hands: int) -> Out:
        c = self.cfg
        r = f.ratio
        if self.state == HELD:
            return self._held(f, fist, x, y, t)
        if self.state == CLOSING:
            if r < c.close_ratio and not fist and hands == 1:
                self._cn += 1
                if (t - self._cs) * 1000.0 >= c.close_confirm_ms and self._cn >= c.close_confirm_frames:
                    self.state = HELD
                    self._hold = (x, y)
                    self._os, self._on, self._fs, self._fn = None, 0, None, 0
                    return self._out("press", x, y, r)
                return self._out("none", x, y, r)
            self.state = IDLE
        if r >= c.arm_ratio and not fist:
            self._armed = True
        if self._armed and r < c.close_ratio and not fist and hands == 1:
            self.state = CLOSING
            self._cs, self._cn = t, 1
        return self._out("none", x, y, r)

    def _held(self, f: Features, fist: bool, x: float, y: float, t: float) -> Out:
        c = self.cfg
        r = f.ratio
        if fist:
            self._fs = t if self._fs is None else self._fs
            self._fn += 1
            if (t - self._fs) * 1000.0 >= c.fist_cancel_ms and self._fn >= c.fist_cancel_frames:
                return self._end("cancel", "fist", t, r)
        else:
            self._fs, self._fn = None, 0
        if r <= c.guard_ratio:
            self._hold = (x, y)
        if r > c.open_ratio:
            self._os = t if self._os is None else self._os
            self._on += 1
            if (t - self._os) * 1000.0 >= c.open_confirm_ms and self._on >= c.open_confirm_frames:
                if (self._os - self._cs) * 1000.0 < c.min_pinch_ms:
                    return self._end("cancel", "short", t, r)
                return self._end("release", "", t, r)
        else:
            self._os, self._on = None, 0
        return self._out("hold", self._hold[0], self._hold[1], r, held=(t - self._cs) * 1000.0)


def replay(frames, cfg: Optional[PinchConfig] = None, project=None) -> list:
    """Run a recorded sequence of (t, landmarks or None, label, score, side)."""
    m = PinchMachine(cfg, project)
    out = []
    for t, lm, label, score, side in frames:
        out.append(m.lost(t) if lm is None else m.update(lm, label, score, t, side))
    return out

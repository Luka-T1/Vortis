"""The skin of a freely sculpted body: a few square patches of points around it.

Every body starts as one of the simple shapes and keeps the same points while
hands move them, so the skin never tears. The points are also the fit points of
one smooth surface per patch, and neighbouring patches share their border
points, which is what lets Inventor get a real closed solid instead of triangles.

Points are stored in a unit cube (-0.5 to 0.5) and stretched by the size of the body.
"""
from __future__ import annotations

import functools
import math

import numpy as np

BASES = ("box", "cylinder", "cone", "sphere")
CELLS = {"box": 16, "sphere": 16, "cylinder": 10, "cone": 10}
TIP = 0.08          # a sculpted cone ends in a small flat, a surface cannot close in a single point
FORMS = ("smooth", "round", "taper", "twist", "bend", "bulge", "push")
SIDES = {"top": (2, 1), "bottom": (2, -1), "right": (0, 1), "left": (0, -1), "back": (1, 1), "front": (1, -1)}


class NetError(ValueError):
    pass


# ── The points of a fresh body ────────────────────────────────────────────

def _cube(n: int, warp) -> list:
    """Six patches of an n x n grid; u x v points out of the body."""
    t = np.linspace(-0.5, 0.5, n + 1)
    out = []
    for axis in range(3):
        for s in (1, -1):
            g = np.zeros((n + 1, n + 1, 3))
            a, b = (axis + 1) % 3, (axis + 2) % 3
            g[..., axis] = s / 2
            g[..., a], g[..., b] = (t[None, :], t[:, None]) if s > 0 else (t[:, None], t[None, :])
            out.append(warp(g))
    return out


def _ball(g):
    w = np.tan(g * math.pi / 2)
    return w / np.linalg.norm(w, axis=-1, keepdims=True) / 2


def _round(n: int, low: float, high: float) -> list:
    """A cylinder or a cone: four side patches, and five patches on each end."""
    t = np.linspace(0, 1, n + 1)
    out = []

    def rim(q, f):
        a = math.pi / 4 + math.pi / 2 * (q + f)
        return np.stack([np.cos(a), np.sin(a)], axis=-1)

    corner = [np.array(rim(q, 0.0)) * 0.5 for q in range(4)]
    for q in range(4):
        r = low + (high - low) * t[:, None]
        ring = rim(q, t)[None, :, :] * r[..., None]
        out.append(np.concatenate([ring, np.broadcast_to((t - 0.5)[:, None, None], (n + 1, n + 1, 1))], axis=-1))
    for z, r, s in ((0.5, high, 1), (-0.5, low, -1)):
        flat = []
        u, v = t[None, :, None], t[:, None, None]
        c = corner
        flat.append((1 - v) * ((1 - u) * c[2] + u * c[3]) + v * ((1 - u) * c[1] + u * c[0]))
        for q in range(4):
            inner = (1 - t)[:, None] * c[q] + t[:, None] * c[(q + 1) % 4]
            flat.append(v * inner[None] + (1 - v) * rim(q, t)[None])
        for g in flat:
            p = np.concatenate([np.broadcast_to(g * r, (n + 1, n + 1, 2)), np.full((n + 1, n + 1, 1), z)], axis=-1)
            out.append(p if s > 0 else p.transpose(1, 0, 2))
    return out


@functools.lru_cache(maxsize=None)
def skin(base: str) -> tuple:
    """(points, patches): unit points without repeats and, per patch, their numbers as rows of v by u."""
    if base not in BASES:
        raise NetError(f"a body cannot be sculpted from '{base}'")
    n = CELLS[base]
    grids = (_cube(n, lambda g: g) if base == "box" else _cube(n, _ball) if base == "sphere"
             else _round(n, 0.5, 0.5 if base == "cylinder" else 0.5 * TIP))
    seen, points, patches = {}, [], []
    for g in grids:
        ids = np.empty((n + 1, n + 1), dtype=int)
        for i in range(n + 1):
            for j in range(n + 1):
                key = tuple(np.round(g[i, j], 7) + 0.0)
                if key not in seen:
                    seen[key] = len(points)
                    points.append(g[i, j])
                ids[i, j] = seen[key]
        mid, uv = g[n // 2, n // 2], np.cross(g[n // 2, n // 2 + 1] - g[n // 2, n // 2],
                                              g[n // 2 + 1, n // 2] - g[n // 2, n // 2])
        patches.append(ids if np.dot(mid, uv) > 0 else ids.T)
    pts = np.array(points)
    pts.setflags(write=False)
    return pts, tuple(patches)


def fresh(base: str) -> tuple:
    return tuple(round(float(v), 6) for v in skin(base)[0].ravel())


def layout(base: str) -> dict:
    """What the HUD needs to draw a body: the patches as flat rows of point numbers."""
    return {"n": CELLS[base], "patches": [p.ravel().tolist() for p in skin(base)[1]]}


def points(base: str, flat, size=(1, 1, 1)) -> np.ndarray:
    try:
        a = np.asarray(flat, dtype=float).reshape(-1, 3)
    except (TypeError, ValueError):
        raise NetError("the sculpted shape is not readable") from None
    if len(a) != len(skin(base)[0]) or not np.isfinite(a).all():
        raise NetError("the sculpted shape does not match its body")
    return a * np.asarray(size, dtype=float)


def settle(mm: np.ndarray) -> tuple:
    """(unit points, size, centre) of points in millimetres."""
    lo, hi = mm.min(axis=0), mm.max(axis=0)
    size = np.maximum(hi - lo, 1e-6)
    mid = (hi + lo) / 2
    unit = (mm - mid) / size
    return tuple(round(float(v), 6) for v in unit.ravel()), size.tolist(), mid.tolist()


# ── Smooth surfaces through the points ────────────────────────────────────

@functools.lru_cache(maxsize=None)
def knots(n: int) -> tuple:
    """Clamped cubic knots for n + 1 evenly spaced fit points."""
    inner = [(j + j + 1 + j + 2) / 3 / n for j in range(1, n - 2)]
    return (0.0,) * 4 + tuple(inner) + (1.0,) * 4


def _basis(n: int, t) -> tuple[np.ndarray, np.ndarray]:
    """Values and first derivatives of the n + 1 cubic basis functions at every t."""
    k, t = np.array(knots(n)), np.asarray(t, dtype=float)
    cols = len(k) - 1
    b = np.zeros((len(t), cols))
    span = np.clip(np.searchsorted(k, t, side="right") - 1, 3, n)
    b[np.arange(len(t)), span] = 1.0

    def step(b, d):
        out = np.zeros((len(t), cols - d))
        for i in range(cols - d):
            left, right = k[i + d] - k[i], k[i + d + 1] - k[i + 1]
            if left > 0:
                out[:, i] += (t - k[i]) / left * b[:, i]
            if right > 0:
                out[:, i] += (k[i + d + 1] - t) / right * b[:, i + 1]
        return out

    b2 = step(step(b, 1), 2)
    d = np.zeros((len(t), n + 1))
    for i in range(n + 1):
        left, right = k[i + 3] - k[i], k[i + 4] - k[i + 1]
        if left > 0:
            d[:, i] += 3 / left * b2[:, i]
        if right > 0:
            d[:, i] -= 3 / right * b2[:, i + 1]
    return step(b2, 3), d


@functools.lru_cache(maxsize=None)
def _solve(n: int) -> np.ndarray:
    return np.linalg.inv(_basis(n, np.linspace(0, 1, n + 1))[0])


@functools.lru_cache(maxsize=None)
def _gauss(n: int) -> tuple:
    x, w = np.polynomial.legendre.leggauss(5)
    k = sorted(set(knots(n)))
    t = np.concatenate([(a + b) / 2 + (b - a) / 2 * x for a, b in zip(k, k[1:])])
    return (*_basis(n, t), np.concatenate([(b - a) / 2 * w for a, b in zip(k, k[1:])]))


def _spread(rows, cols, c) -> np.ndarray:
    """Both directions of a patch one after the other: the same sum as in one go, for far less work."""
    return cols @ np.tensordot(rows, c, 1)


def poles(base: str, mm: np.ndarray) -> list:
    """Control points per patch, rows of v by u. Borders depend on border points only, so they agree."""
    inv = _solve(CELLS[base])
    return [_spread(inv, inv, mm[p]) for p in skin(base)[1]]


def volume(base: str, mm: np.ndarray) -> float:
    """Exact volume inside the smooth surfaces; negative when the body is turned inside out."""
    b, d, w = _gauss(CELLS[base])
    total = 0.0
    for c in poles(base, mm):
        s, su, sv = _spread(b, b, c), _spread(b, d, c), _spread(d, b, c)
        total += float(w @ (s * np.cross(su, sv)).sum(-1) @ w) / 3
    return total


def solid(base: str, mm: np.ndarray) -> dict:
    """The closed body as corners, edges and faces. A face is walked counter-clockwise seen from outside;
    `against` says that the walk runs from the end of the edge to its start."""
    n = CELLS[base]
    ids = skin(base)[1]
    corners, edges, faces, known = {}, [], [], {}
    for p, c in zip(ids, poles(base, mm)):
        walk = [(p[0, :], c[0, :]), (p[:, n], c[:, n]), (p[n, ::-1], c[n, ::-1]), (p[::-1, 0], c[::-1, 0])]
        loop = []
        for line, pole in walk:
            a, b, key = int(line[0]), int(line[-1]), frozenset(int(i) for i in line)
            for v in (a, b):
                corners.setdefault(v, len(corners))
            if key not in known:
                known[key] = (len(edges), a)
                edges.append({"a": corners[a], "b": corners[b], "poles": pole})
            at, first = known[key]
            loop.append((at, first != a))
        faces.append({"poles": c, "loop": loop})
    order = sorted(corners, key=corners.get)
    return {"n": n, "corners": [mm[v] for v in order], "edges": edges, "faces": faces}


# ── Triangles, for a quick look ───────────────────────────────────────────

@functools.lru_cache(maxsize=None)
def triangles(base: str) -> tuple:
    out = []
    for p in skin(base)[1]:
        a, b, c, d = p[:-1, :-1], p[:-1, 1:], p[1:, 1:], p[1:, :-1]
        out += [np.stack([a, b, c], -1).reshape(-1, 3), np.stack([a, c, d], -1).reshape(-1, 3)]
    return tuple(int(i) for i in np.concatenate(out).ravel())


@functools.lru_cache(maxsize=None)
def _links(base: str) -> tuple:
    """Neighbours of every point along the grid, as two index arrays and the count per point."""
    pairs = set()
    for p in skin(base)[1]:
        for a, b in ((p[:, :-1], p[:, 1:]), (p[:-1], p[1:])):
            for i, j in zip(a.ravel().tolist(), b.ravel().tolist()):
                pairs.add((i, j))
                pairs.add((j, i))
    i, j = np.array(sorted(pairs)).T
    return i, j, np.bincount(i)


def smoothed(base: str, mm: np.ndarray, times: int = 1, share: float = 0.5) -> np.ndarray:
    i, j, count = _links(base)
    for _ in range(times):
        near = np.zeros_like(mm)
        np.add.at(near, i, mm[j])
        mm = mm + share * (near / count[:, None] - mm)
    return mm


def push(mm: np.ndarray, at, by, radius: float) -> np.ndarray:
    """Move the points around `at` by the vector `by`, fading out to the radius."""
    d = np.linalg.norm(mm - np.asarray(at, dtype=float), axis=1) / max(radius, 1e-6)
    f = np.where(d < 1, (1 - np.minimum(d, 1) ** 2) ** 2, 0.0)
    return mm + f[:, None] * np.asarray(by, dtype=float)


def form(base: str, mm: np.ndarray, op: str, amount=None, side: str = "", radius=None) -> np.ndarray:
    """A change of the whole body said by voice. Up is the body's own z."""
    lo, hi = mm.min(axis=0), mm.max(axis=0)
    size, mid = hi - lo, (hi + lo) / 2
    t = (mm[:, 2] - lo[2]) / max(size[2], 1e-9)
    out = mm.copy()
    if op == "smooth":
        return smoothed(base, mm, int(min(60, max(1, 4 if amount is None else amount))))
    if op == "round":
        f = 0.35 if amount is None else min(1.0, max(0.0, amount))
        d = (mm - mid) / (size / 2)
        ball = d / np.maximum(np.linalg.norm(d, axis=1, keepdims=True), 1e-9) * (size / 2) + mid
        return mm + f * (ball - mm)
    if op == "taper":
        f = 0.6 if amount is None else amount
        if not 0.02 <= f <= 20:
            raise NetError("a taper is a factor: 0.5 makes that end half as wide")
        s = 1 + (f - 1) * (1 - t if side == "bottom" else t)
        out[:, :2] = mid[:2] + (mm[:, :2] - mid[:2]) * s[:, None]
        return out
    if op == "twist":
        a = math.radians(45 if amount is None else amount) * (t - 0.5)
        x, y = (mm[:, :2] - mid[:2]).T
        out[:, 0], out[:, 1] = mid[0] + x * np.cos(a) - y * np.sin(a), mid[1] + x * np.sin(a) + y * np.cos(a)
        return out
    if op == "bend":
        a = math.radians(30 if amount is None else amount)
        if abs(a) < 1e-6:
            return out
        if abs(a) > math.pi:
            raise NetError("a bend goes up to 180 degrees")
        axis = 1 if side in ("front", "back") else 0
        r = size[2] / abs(a)
        if r <= size[axis] / 2:
            raise NetError("the body is too thick for such a sharp bend")
        s = (1 if a > 0 else -1) * (-1 if side in ("left", "front") else 1)
        x, w = (mm[:, axis] - mid[axis]) * s, abs(a) * t
        out[:, axis] = mid[axis] + s * (r - (r - x) * np.cos(w))
        out[:, 2] = lo[2] + (r - x) * np.sin(w)
        return out
    if op == "bulge":
        f = 0.25 if amount is None else amount
        if not -0.9 <= f <= 5:
            raise NetError("a bulge is a share: 0.3 is 30 percent wider in the middle, -0.3 is a waist")
        s = 1 + f * (1 - (2 * t - 1) ** 2)
        out[:, :2] = mid[:2] + (mm[:, :2] - mid[:2]) * s[:, None]
        return out
    if op == "push":
        if side not in SIDES:
            raise NetError(f"say the side: {', '.join(SIDES)}")
        k, s = SIDES[side]
        by, at = np.zeros(3), mid.copy()
        by[k] = s * (0.2 * size[k] if amount is None else amount)
        others = [size[i] for i in range(3) if i != k]
        r = max(others) * 0.45 if radius is None else radius
        front = mm[np.linalg.norm(np.delete(mm - mid, k, axis=1), axis=1) <= max(r * 0.35, min(others) * 0.2)]
        at[k] = (front[:, k] * s).max() * s if len(front) else mid[k] + s * size[k] / 2
        return push(mm, at, by, r)
    raise NetError(f"forms are {', '.join(FORMS)}")

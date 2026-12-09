from __future__ import annotations

import math
from typing import Optional

MIN_POINTS = 18
MIN_SPAN = 0.06
SCALE_MM = 200.0


def _d(a, b) -> float:
    return math.hypot(a[0] - b[0], a[1] - b[1])


def _box(points):
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def _perp(p, a, b) -> float:
    ab = _d(a, b)
    if ab < 1e-9:
        return _d(p, a)
    return abs((b[0] - a[0]) * (a[1] - p[1]) - (a[0] - p[0]) * (b[1] - a[1])) / ab


def simplify(points, eps: float):
    if len(points) < 3:
        return list(points)
    idx, far = 0, 0.0
    for i in range(1, len(points) - 1):
        d = _perp(points[i], points[0], points[-1])
        if d > far:
            idx, far = i, d
    if far > eps:
        left = simplify(points[:idx + 1], eps)
        right = simplify(points[idx:], eps)
        return left[:-1] + right
    return [points[0], points[-1]]


def mm(value: float, scale: float = SCALE_MM) -> float:
    from core.copilot import nice

    return nice(max(value * scale, 1.0))


def classify(points, scale: float = SCALE_MM) -> Optional[dict]:
    if len(points) < MIN_POINTS:
        return None
    x0, y0, x1, y1 = _box(points)
    w, h = x1 - x0, y1 - y0
    diag = math.hypot(w, h)
    if max(w, h) < MIN_SPAN:
        return None
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    closed = _d(points[0], points[-1]) < 0.28 * diag
    if not closed:
        if min(w, h) < 0.12 * max(w, h):
            return {"shape": "line", "length_mm": mm(max(w, h), scale),
                    "axis": "x" if w >= h else "y"}
        return None
    mx = sum(p[0] for p in points) / len(points)
    my = sum(p[1] for p in points) / len(points)
    radii = [_d(p, (mx, my)) for p in points]
    mean = sum(radii) / len(radii)
    spread = (sum((r - mean) ** 2 for r in radii) / len(radii)) ** 0.5 / (mean or 1e-9)
    ratio = w / h if h else 99
    if spread < 0.13 and 0.75 < ratio < 1.33:
        return {"shape": "circle", "diameter_mm": mm((w + h) / 2, scale)}
    path = list(points) + [points[0]]
    verts = simplify(path, 0.07 * diag)
    corners = len(verts) - 1
    if corners == 3:
        return {"shape": "triangle", "width_mm": mm(w, scale), "height_mm": mm(h, scale)}
    if corners in (4, 5):
        return {"shape": "rectangle", "width_mm": mm(w, scale), "depth_mm": mm(h, scale)}
    if 6 <= corners <= 8 and spread < 0.2:
        return {"shape": "polygon", "sides": corners, "diameter_mm": mm((w + h) / 2, scale)}
    if spread < 0.2:
        return {"shape": "slot", "length_mm": mm(max(w, h), scale), "width_mm": mm(min(w, h), scale)}
    return None


def from_hands(a, b, mode: str = "box", scale: float = SCALE_MM) -> Optional[dict]:
    dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
    if max(dx, dy) < MIN_SPAN:
        return None
    if mode == "circle":
        return {"shape": "circle", "diameter_mm": mm(_d(a, b), scale)}
    return {"shape": "rectangle", "width_mm": mm(dx, scale), "depth_mm": mm(max(dy, 0.02), scale)}


def to_params(shape: dict, thickness: float = 20.0) -> tuple[str, dict]:
    s = shape.get("shape")
    if s == "rectangle":
        return "extrude", {"shape": "rectangle", "width": shape["width_mm"], "depth": shape["depth_mm"],
                           "distance": thickness}
    if s == "circle":
        return "extrude", {"shape": "circle", "diameter": shape["diameter_mm"], "distance": thickness}
    if s == "polygon":
        return "extrude", {"shape": "polygon", "sides": shape["sides"], "diameter": shape["diameter_mm"],
                           "distance": thickness}
    if s == "slot":
        return "extrude", {"shape": "slot", "length": shape["length_mm"], "width": shape["width_mm"],
                           "distance": thickness}
    if s == "triangle":
        return "extrude", {"shape": "polygon", "sides": 3,
                           "diameter": max(shape["width_mm"], shape["height_mm"]), "distance": thickness}
    return "", {}


def describe(shape: dict) -> str:
    s = shape.get("shape")
    if s == "rectangle":
        return f"rectangle {shape['width_mm']:g} x {shape['depth_mm']:g} mm"
    if s == "circle":
        return f"circle {shape['diameter_mm']:g} mm"
    if s == "triangle":
        return f"triangle {shape['width_mm']:g} x {shape['height_mm']:g} mm"
    if s == "polygon":
        return f"{shape['sides']}-sided polygon {shape['diameter_mm']:g} mm"
    if s == "slot":
        return f"slot {shape['length_mm']:g} x {shape['width_mm']:g} mm"
    if s == "line":
        return f"line {shape['length_mm']:g} mm"
    return "shape"

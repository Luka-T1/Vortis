from __future__ import annotations

from typing import Optional

from core import airshape
from core.inventor import sizes

TOOLS = ("draw", "hole", "pocket", "slot", "boss")
TAP_SPAN = 3.0
DEFAULT_HOLE = 6.6


def _span(points) -> tuple[float, float, float, float]:
    xs = [p[0] for p in points]
    ys = [p[1] for p in points]
    return min(xs), min(ys), max(xs), max(ys)


def shape_of(points, grid: float = 0.0) -> Optional[dict]:
    pts = [(float(p[0]), float(p[1])) for p in points or [] if len(p) >= 2]
    if not pts:
        return None
    x0, y0, x1, y1 = _span(pts)
    cx, cy = sizes.snap((x0 + x1) / 2, grid or 0.5), sizes.snap((y0 + y1) / 2, grid or 0.5)
    scale = max(x1 - x0, y1 - y0)
    if scale < TAP_SPAN:
        return {"shape": "point", "x": cx, "y": cy}
    unit = [((x - x0) / scale, (y - y0) / scale) for x, y in pts]
    if len(unit) < airshape.MIN_POINTS:
        unit = [unit[0]] * (airshape.MIN_POINTS - len(unit)) + unit
    found = airshape.classify(unit, scale=scale)
    if not found:
        return None
    found.update(x=cx, y=cy)
    if found["shape"] == "line":
        found = {"shape": "slot", "length_mm": found["length_mm"], "width_mm": sizes.hole(scale * 0.15)[0],
                 "axis": found["axis"], "x": cx, "y": cy}
    return found


def to_call(shape: dict, tool: str, thickness: float) -> tuple[str, dict, str]:
    tool = tool if tool in TOOLS else "draw"
    s = shape.get("shape")
    at = {"x": shape["x"], "y": shape["y"]}
    if tool == "hole" or s == "point" or (tool == "draw" and s == "circle"):
        drawn = shape.get("diameter_mm") or DEFAULT_HOLE
        d, name = sizes.hole(drawn)
        return "hole", dict(at, diameter=d, depth="through"), f"hole {name}" if name.startswith("drill") else f"hole {name} {d:g} mm"
    if tool == "boss":
        act, params = airshape.to_params(shape, sizes.wall([thickness]) * 2 if thickness else 5.0)
        if not act:
            raise ValueError(f"{airshape.describe(shape)} cannot be a boss")
        return act, dict(params, **at, on="top", operation="join"), f"boss {airshape.describe(shape)}"
    if tool == "slot" and s not in ("slot",):
        length = max(shape.get("width_mm") or 0, shape.get("depth_mm") or 0, shape.get("diameter_mm") or 0)
        width = min(v for v in (shape.get("width_mm"), shape.get("depth_mm"), shape.get("diameter_mm")) if v)
        if length <= width:
            width = sizes.hole(length * 0.3)[0]
        shape = {"shape": "slot", "length_mm": length, "width_mm": width, "x": at["x"], "y": at["y"]}
    act, params = airshape.to_params(shape, 1.0)
    if not act:
        raise ValueError(f"{airshape.describe(shape)} cannot be cut")
    depth = "through" if tool == "slot" else sizes.pocket(thickness) if thickness else "through"
    params.update(at, operation="cut", on="top", distance=depth)
    what = "slot" if shape.get("shape") == "slot" else "pocket"
    size = "through" if depth == "through" else f"{depth:g} mm deep"
    return act, params, f"{what} {airshape.describe(shape)}, {size}"

from __future__ import annotations

import math

CLEARANCE = (("M2", 2.4), ("M2.5", 2.9), ("M3", 3.4), ("M4", 4.5), ("M5", 5.5), ("M6", 6.6),
             ("M8", 9.0), ("M10", 11.0), ("M12", 13.5), ("M16", 17.5), ("M20", 22.0))
DRILLS = (1.0, 1.5, 2.0, 2.5, 3.0, 3.5, 4.0, 4.5, 5.0, 5.5, 6.0, 6.5, 7.0, 8.0, 8.5, 9.0, 10.0, 11.0,
          12.0, 13.0, 14.0, 15.0, 16.0, 18.0, 20.0, 22.0, 25.0, 28.0, 30.0, 32.0, 35.0, 40.0, 45.0, 50.0,
          55.0, 60.0, 70.0, 80.0, 90.0, 100.0)
WALLS = (0.8, 1.0, 1.2, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0)
RADII = (0.5, 1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 5.0, 6.0, 8.0, 10.0, 12.0, 16.0, 20.0)
CLEARANCE_SNAP = 0.12
MIN_LIGAMENT = 2.0
MIN_FLOOR = 1.5


def _nearest(values, v: float) -> float:
    return min(values, key=lambda s: abs(s - v))


def hole(drawn: float) -> tuple[float, str]:
    drawn = max(float(drawn), 0.5)
    name, d = min(CLEARANCE, key=lambda c: abs(c[1] - drawn))
    if abs(d - drawn) <= CLEARANCE_SNAP * drawn:
        return d, f"{name} clearance"
    d = _nearest(DRILLS, drawn)
    return d, f"drill {d:g}"


def wall(size_mm) -> float:
    dims = [float(v) for v in size_mm or [] if v]
    if not dims:
        return 2.0
    return _nearest(WALLS, max(1.0, min(dims) * 0.08))


def fillet(size_mm) -> float:
    dims = [float(v) for v in size_mm or [] if v]
    if not dims:
        return 1.0
    return _nearest(RADII, min(dims) * 0.1)


def chamfer(size_mm) -> float:
    return max(0.5, _nearest(RADII, fillet(size_mm) * 0.5))


def floor(thickness: float) -> float:
    return max(MIN_FLOOR, _nearest(WALLS, thickness * 0.2))


def pocket(thickness: float) -> float:
    t = float(thickness)
    if t <= MIN_FLOOR + 0.5:
        raise ValueError("the part is too thin for a pocket")
    depth = t - floor(t)
    step = 0.5 if depth < 10 else 1.0
    return max(0.5, math.floor(depth / step) * step)


def lighten(width: float, depth: float, thickness: float = 0.0, center=(0.0, 0.0)) -> dict:
    w, d = float(width), float(depth)
    span = min(w, d)
    if span < 12:
        raise ValueError("the face is too small for lightening holes")
    dia = _nearest(DRILLS, span * 0.22)
    lig = max(MIN_LIGAMENT, dia * 0.5, float(thickness) * 0.5)
    margin = max(3.0, dia * 0.6)
    while dia > 2.0:
        cols = int((w - 2 * margin + lig) // (dia + lig))
        rows = int((d - 2 * margin + lig) // (dia + lig))
        if cols >= 1 and rows >= 1:
            break
        dia = DRILLS[max(0, DRILLS.index(dia) - 1)]
        lig = max(MIN_LIGAMENT, dia * 0.5, float(thickness) * 0.5)
        margin = max(3.0, dia * 0.6)
    else:
        raise ValueError("no room for lightening holes")
    pitch = dia + lig
    cx, cy = float(center[0]), float(center[1])
    x0 = cx - (cols - 1) * pitch / 2
    y0 = cy - (rows - 1) * pitch / 2
    points = [(round(x0 + i * pitch, 2), round(y0 + j * pitch, 2)) for j in range(rows) for i in range(cols)]
    removed = len(points) * math.pi * dia * dia / 4 / (w * d)
    return {"diameter": dia, "cols": cols, "rows": rows, "pitch": round(pitch, 2),
            "points": points, "removed": round(removed, 3)}


def clear_of(points, diameter: float, regions, gap: float) -> list:
    reach = float(diameter) / 2 + float(gap)
    kept = []
    for x, y in points:
        hit = False
        for x0, y0, x1, y1 in regions:
            dx = max(x0 - x, 0.0, x - x1)
            dy = max(y0 - y, 0.0, y - y1)
            if math.hypot(dx, dy) < reach:
                hit = True
                break
        if not hit:
            kept.append((x, y))
    return kept


def snap(value: float, step: float) -> float:
    if step <= 0:
        return round(float(value), 2)
    return round(round(float(value) / step) * step, 2)

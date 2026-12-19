"""Upright built from the suspension points of a setup, then measured against those points.

The part keeps the vehicle axes: x forward, y from the car centre to the wheel, z up from the ground,
so every joint sits at its setup coordinates and can be read back with core.inventor.hardpoints.
"""
from __future__ import annotations

import math

from core.inventor import geom, measure
from core.inventor.checks import TOL_MM, compare, flag
from core.inventor.ops import ModelError

JOINTS = ("lbj", "ubj", "tie_out")
CENTER = "wheel_center"
SIZES = {"plate": 16.0, "web": 24.0, "boss": 26.0, "joint_bore": 10.0, "joint_length": 20.0,
         "housing": 72.0, "bearing_bore": 55.0, "housing_length": 36.0}


def sizes(given: dict | None = None) -> dict:
    out = dict(SIZES)
    for key, value in (given or {}).items():
        if key not in out:
            raise ModelError(f"upright has no size '{key}'; use {', '.join(SIZES)}")
        out[key] = float(value)
    if min(out.values()) <= 0:
        raise ModelError("upright sizes must be greater than zero")
    if out["joint_bore"] >= out["boss"] or out["bearing_bore"] >= out["housing"]:
        raise ModelError("a bore must be smaller than the material around it")
    return out


def _span(lo: float, hi: float, y: float, length: float) -> tuple[float, float]:
    """Range along y that holds the plate and the whole joint at y."""
    return min(lo, y - length / 2), max(hi, y + length / 2)


def plan(points: dict, axle: str, given: dict | None = None) -> list[tuple[str, dict]]:
    """Kernel steps for one upright; nothing here talks to Inventor."""
    s = sizes(given)
    c = points[CENTER]
    mid = sum(points[j][1] for j in JOINTS) / len(JOINTS)
    lo, hi = mid - s["plate"] / 2, mid + s["plate"] / 2
    steps: list[tuple[str, dict]] = []

    def solid(name, y0, y1, shape, operation):
        plane = f"pl_{name}"
        steps.append(("work", {"kind": "plane", "method": "offset", "from": "xz", "distance": y0, "name": plane}))
        steps.append(("sketch", {"ops": [{"op": "new", "plane": plane, "name": f"sk_{name}", "coords": "model"}, *shape(y0)]}))
        extent = {"mode": "through"} if y1 is None else {"distance": y1 - y0}
        steps.append(("feature", {"type": "extrude", "sketch": f"sk_{name}", "direction": "positive",
                                  "operation": operation, "name": name, **extent}))

    def disc(p, diameter):
        return lambda y: [{"op": "circle", "center": [p[0], y, p[2]], "diameter": diameter}]

    def web(p):
        dx, dz = p[0] - c[0], p[2] - c[2]
        n = math.hypot(dx, dz)
        if n < (s["housing"] + s["boss"]) / 2:
            raise ModelError("a joint is too close to the wheel bearing for this housing")
        ox, oz = -dz / n * s["web"] / 2, dx / n * s["web"] / 2
        ring = [(c[0] + ox, c[2] + oz), (p[0] + ox, p[2] + oz), (p[0] - ox, p[2] - oz), (c[0] - ox, c[2] - oz)]
        return lambda y: [{"op": "polyline", "points": [[a, y, b] for a, b in ring], "closed": True}]

    y0, y1 = _span(lo, hi, c[1], s["housing_length"])
    solid("housing", y0, y1, disc(c, s["housing"]), "new_body")
    low = y0
    for j in JOINTS:
        solid(f"web_{j}", lo, hi, web(points[j]), "join")
    for j in JOINTS:
        a, b = _span(lo, hi, points[j][1], s["joint_length"])
        low = min(low, a)
        solid(f"boss_{j}", a, b, disc(points[j], s["boss"]), "join")
    solid("bearing", low - 1, None, disc(c, s["bearing_bore"]), "cut")
    for j in JOINTS:
        solid(f"bore_{j}", low - 1, None, disc(points[j], s["joint_bore"]), "cut")
    for j in (CENTER, *JOINTS):
        steps.append(("work", {"kind": "point", "method": "coordinates", "at": list(points[j]), "name": f"{axle}_{j}",
                               "visible": True}))
    return steps


def verify(k, points: dict, axle: str, given: dict | None = None) -> list:
    """Measured bores, joint spacing and outline against the setup, all from the finished solid."""
    s = sizes(given)
    out = [compare("solid bodies", 1, len(measure.solids(k.cd)), 0, "")]
    walls = [f for f in k.topo().faces if f.type == "cylinder" and f.concave and abs(abs(f.axis[1]) - 1) < 1e-9]
    for j in (CENTER, *JOINTS):
        p, want = points[j], s["bearing_bore"] if j == CENTER else s["joint_bore"]
        near = [f for f in walls if math.hypot(f.origin[0] - p[0], f.origin[2] - p[2]) < 1.0]
        if not near:
            out.append(flag(f"bore at {j}", False, "no bore found there"))
            continue
        f = near[0]
        out.append(compare(f"{j} bore position x, z", [p[0], p[2]], [f.origin[0], f.origin[2]]))
        out.append(compare(f"{j} bore diameter", want, f.diameter))
        lo, hi = min(g.box[0][1] for g in near), max(g.box[1][1] for g in near)
        out.append(flag(f"{j} lies inside its bore", lo - TOL_MM <= p[1] <= hi + TOL_MM, f"y {p[1]:g} in {lo:.3f} to {hi:.3f}"))
    marks = {w.Name: geom.tup(w.Point) for w in (k.cd.WorkPoints.Item(i) for i in range(1, k.cd.WorkPoints.Count + 1))}
    for a, b in (("lbj", "ubj"), ("lbj", "tie_out"), ("ubj", "tie_out")):
        got = math.dist(marks[f"{axle}_{a}"], marks[f"{axle}_{b}"])
        out.append(compare(f"distance {a} to {b}", math.dist(points[a], points[b]), got))
    return out


def build(k, points: dict, axle: str, given: dict | None = None) -> dict:
    checks = []
    for action, params in plan(points, axle, given):
        res = k.run(action, params)
        checks += res["checks"]
        if not res["ok"]:
            raise ModelError(f"upright step {params.get('name') or action} failed: {res['message']}")
    final = verify(k, points, axle, given)
    checks += [c.as_dict() for c in final]
    bad = [c.text() for c in final if not c.ok]
    if bad:
        raise ModelError("the upright does not match the setup: " + "; ".join(bad))
    return {"axle": axle, "checks": checks, "sizes": sizes(given), "volume_mm3": measure.volume_mass(k.cd)["volume_mm3"]}


def from_setup(app, setup: dict, axle: str = "front", given: dict | None = None) -> dict:
    """New part document with the upright of one axle; a failed build closes it again."""
    from core.inventor import kernel

    k = kernel.new_part(app, f"upright {axle}")
    try:
        return build(k, setup[axle], axle, given)
    except Exception:
        k.doc.Close(True)
        raise

"""Turns the bodies of the modelling desk (core/clay.py) into one real Inventor part.

Every body becomes its own sketch and feature through the middle of the body, so
the direction Inventor gives a plane does not matter. The solids are then joined
and the cutting bodies taken away. The volume of every body is read back.
"""
from __future__ import annotations

import math

from core.clay import FREE, axes_of
from core.inventor import geom, kernel, measure
from core.inventor.ops import ModelError

ORIGIN = {"yz": (1.0, 0.0, 0.0), "xz": (0.0, 1.0, 0.0), "xy": (0.0, 0.0, 1.0)}
VOLUME_TOL = 1e-3       # share of the body's volume; Inventor integrates curved faces numerically


def volume_of(p: dict) -> float:
    if p["kind"] == FREE:
        from core import clay, clay_net

        return clay_net.volume(p["base"], clay.skin(p))
    a, b, c = p["size"]
    return {"box": a * b * c, "cylinder": math.pi * a * a / 4 * c, "cone": math.pi * a * a / 12 * c,
            "sphere": math.pi * a ** 3 / 6}[p["kind"]]


def _tolerance(p: dict) -> float:
    return 5e-3 if p["kind"] == FREE else VOLUME_TOL


def _at(c, *moves) -> list:
    out = list(c)
    for direction, d in moves:
        out = [o + u * d for o, u in zip(out, direction)]
    return [round(v, 6) for v in out]


def _plane(name: str, at, normal, a, b) -> tuple[list, str]:
    """Steps for the plane through `at`, and its name. Along the main axes it is an offset the user can edit."""
    for base, n in ORIGIN.items():
        along = geom.dot(n, normal)
        if abs(abs(along) - 1) < 1e-9:
            d = round(geom.dot(at, n), 6)
            if abs(d) < 1e-6:
                return [], base
            return [("work", {"kind": "plane", "method": "offset", "from": base, "distance": d, "name": name})], name
    points = [_at(at), _at(at, (a, 10)), _at(at, (b, 10))]
    return [("work", {"kind": "plane", "method": "three_points", "points": points, "name": name})], name


def plan(p: dict) -> list[dict]:
    """Kernel steps for one body: {action, params, optional}. Nothing here talks to Inventor."""
    tag = p["name"].replace(" ", "_")
    x, y, z = axes_of(p["quat"])
    c, (sx, sy, sz) = p["pos"], p["size"]
    plane, sketch, dims = f"{tag}_plane", f"{tag}_sketch", []
    if p["kind"] == "box":
        steps, on = _plane(plane, c, z, x, y)
        ring = [_at(c, (x, i * sx / 2), (y, j * sy / 2)) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]
        shape = [{"op": "polyline", "points": ring, "closed": True}]
        dims = [{"op": "constrain", "kind": "parallel", "a": "l1", "b": "l3"},
                {"op": "constrain", "kind": "parallel", "a": "l2", "b": "l4"},
                {"op": "constrain", "kind": "perpendicular", "a": "l1", "b": "l2"},
                {"op": "dimension", "kind": "distance", "a": "l1", "value": sx, "name": f"{tag}_width"},
                {"op": "dimension", "kind": "distance", "a": "l2", "value": sy, "name": f"{tag}_depth"}]
        feature = {"type": "extrude", "mode": "symmetric", "distance": sz}
    elif p["kind"] == "cylinder":
        steps, on = _plane(plane, c, z, x, y)
        shape = [{"op": "circle", "center": _at(c), "diameter": sx}]
        dims = [{"op": "dimension", "kind": "diameter", "a": "c1", "value": sx, "name": f"{tag}_diameter"}]
        feature = {"type": "extrude", "mode": "symmetric", "distance": sz}
    elif p["kind"] == "cone":
        steps, on = _plane(plane, c, y, x, z)
        foot = (z, -sz / 2)
        shape = [{"op": "polyline", "closed": True,
                  "points": [_at(c, foot), _at(c, foot, (x, sx / 2)), _at(c, (z, sz / 2))]}]
        dims = [{"op": "constrain", "kind": "perpendicular", "a": "l1", "b": "l3"},
                {"op": "dimension", "kind": "distance", "a": "l1", "value": sx / 2, "name": f"{tag}_radius"},
                {"op": "dimension", "kind": "distance", "a": "l3", "value": sz, "name": f"{tag}_height"}]
        feature = {"type": "revolve", "axis": "l3", "angle": "full"}
    elif p["kind"] == "sphere":
        steps, on = _plane(plane, c, y, x, z)
        shape = [{"op": "arc", "start": _at(c, (z, -sx / 2)), "through": _at(c, (x, sx / 2)), "end": _at(c, (z, sx / 2))},
                 {"op": "line", "start": "a1.end", "end": "a1.start"}]
        dims = [{"op": "dimension", "kind": "radius", "a": "a1", "value": sx / 2, "name": f"{tag}_radius"}]
        feature = {"type": "revolve", "axis": "l2", "angle": "full"}
    else:
        raise ModelError(f"body '{p['kind']}' cannot be built")
    out = [{"action": a, "params": q} for a, q in steps]
    out.append({"action": "sketch", "params": {"ops": [{"op": "new", "plane": on, "name": sketch, "coords": "model"},
                                                       *shape]}})
    out.append({"action": "sketch", "params": {"ops": [dict(d, sketch=sketch) for d in dims]}, "optional": True})
    out.append({"action": "feature", "params": {**feature, "sketch": sketch, "operation": "new_body",
                                                "name": tag}})
    return out


def _total(k) -> float:
    return sum(measure.body_volume(b) for b in measure.solids(k.cd))


def _make(k, p: dict) -> bool:
    """One body as a separate solid. False when Inventor did not take its sketch dimensions."""
    before, dimensioned = _total(k), True
    if p["kind"] == FREE:
        from core.inventor import clay_live

        clay_live.add_base(k.app, k.cd, clay_live.transient(k.app, p)).Name = p["name"].replace(" ", "_")
        dimensioned = False
    for step in [] if p["kind"] == FREE else plan(p):
        res = k.run(step["action"], step["params"])
        if not res["ok"]:
            if not step.get("optional"):
                raise ModelError(f"{p['name']} could not be built: {res['message']}")
            dimensioned = False
    want, got = volume_of(p), _total(k) - before
    if abs(got - want) > max(0.01, _tolerance(p) * want):
        raise ModelError(f"{p['name']} came out with {got:.6g} mm3 instead of {want:.6g}")
    return dimensioned


def _join(k) -> int:
    """Join the solids; how many separate pieces are left, in one body or in more."""
    base = 1
    while base < len(measure.solids(k.cd)):
        n = len(measure.solids(k.cd))
        for tool in range(base + 1, n + 1):
            if k.run("feature", {"type": "combine", "base": base, "tools": tool, "operation": "join"})["ok"]:
                break
        else:
            base += 1
    return sum(measure.pieces(b) for b in measure.solids(k.cd))


def _index(k, volume: float, last: int, tol: float = VOLUME_TOL) -> int:
    """Which solid the cutter just became: normally the last one, checked by its volume."""
    sizes = [measure.body_volume(b) for b in measure.solids(k.cd)]
    near = [i for i, v in enumerate(sizes, 1) if abs(v - volume) <= max(0.01, tol * volume)]
    if not near:
        raise ModelError("the cutting body could not be found again")
    return last if last in near else near[-1]


def _meet(k, a, b) -> bool:
    """Inventor refuses to cut a body the cutter does not reach."""
    from core.inventor.clay_live import constant

    brep = k.app.TransientBRep
    both = brep.Copy(a)
    try:
        brep.DoBoolean(both, brep.Copy(b), constant(k.app, "kBooleanTypeIntersect"))
        return measure.body_volume(both) > 1e-3
    except Exception:       # nothing in common leaves no body to measure
        return False


def _cut(k, p: dict) -> bool:
    """Take the last made body away from every other solid. False when it touched none of them."""
    n = len(measure.solids(k.cd))
    tool = _index(k, volume_of(p), n, _tolerance(p))
    bodies = measure.solids(k.cd)
    targets = [i for i in range(1, n + 1) if i != tool and _meet(k, bodies[i - 1], bodies[tool - 1])]
    if not targets:
        k.cd.Features.Item(k.cd.Features.Count).Delete()     # the cutter was made last
        return False
    before = _total(k) - volume_of(p)
    for left, base in reversed(list(enumerate(reversed(targets)))):
        res = k.run("feature", {"type": "combine", "base": base, "tools": tool, "operation": "cut",
                                "keep_tools": left > 0})
        if not res["ok"]:
            raise ModelError(f"{p['name']} could not be cut out: {res['message']}")
    return _total(k) < before - max(0.01, 1e-6 * before)


def build(k, parts: list) -> dict:
    solids = [p for p in parts if p["role"] == "solid"]
    cuts = [p for p in parts if p["role"] == "cut"]
    if not solids:
        raise ModelError("there is no solid body to build")
    bare = [p["name"] for p in solids if not _make(k, p) and p["kind"] != FREE]
    pieces = _join(k)
    missed = []
    for p in cuts:
        if not _make(k, p) and p["kind"] != FREE:
            bare.append(p["name"])
        if not _cut(k, p):
            missed.append(p["name"])
    return {"solids": len(solids), "cuts": len(cuts), "pieces": pieces, "missed": missed, "bare": bare,
            "volume_mm3": _total(k)}


def from_desk(app, parts: list, name: str = "") -> dict:
    """New part document with everything on the desk; a failed build closes it again."""
    k = kernel.new_part(app, name)
    try:
        return build(k, parts)
    except Exception:
        k.doc.Close(True)
        raise


def report(done: dict) -> str:
    text = f"{done['solids']} bod{'y' if done['solids'] == 1 else 'ies'}"
    if done["cuts"]:
        text += f" and {done['cuts']} cut{'' if done['cuts'] == 1 else 's'}"
    if done["pieces"] > 1:
        text += f". They do not all touch, so the part has {done['pieces']} separate solids"
    if done["missed"]:
        text += ". These cuts touch nothing: " + ", ".join(done["missed"])
    if done["bare"]:
        text += ". Without sketch dimensions: " + ", ".join(done["bare"])
    return text

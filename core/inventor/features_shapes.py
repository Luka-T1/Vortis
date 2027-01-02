"""Revolve, sweep, loft, rib, thicken and combine."""
from __future__ import annotations

import math
from typing import Callable

from core.inventor import geom, measure, refs, work
from core.inventor.checks import Report, TOL_DEG, compare, flag
from core.inventor.enums import NEGATIVE, POSITIVE, SYMMETRIC
from core.inventor.fcommon import DIRECTIONS, deg, finish, mm, num, operation, positive, volume
from core.inventor.ops import ModelError
from core.inventor.sketches import need

NORMAL_TO_PATH, PARALLEL_TO_PATH = 59649, 59650


def _profile_area_centroid(sess, profile) -> tuple[float, tuple]:
    rp = profile.RegionProperties
    c = rp.Centroid
    cm = sess.sk.SketchToModelSpace(c)
    return rp.Area * 100.0, geom.tup(cm)


def _axis_obj(k, sess, ref):
    if isinstance(ref, str) and ref.split(".")[0] in sess.ents:
        return sess.ref(ref)
    if isinstance(ref, dict) and "line" in ref:
        return sess.ref(ref["line"])
    return work.axis_entity(k, ref)


def revolve(k, p: dict, rep: Report) -> dict:
    sess = k.session(p.get("sketch"))
    need(p, "axis", "angle")
    op_name, op = operation(k, p)
    full = str(p["angle"]).lower() in ("full", "360", "360.0")
    angle = 360.0 if full else positive(p["angle"], "angle")
    if angle > 360:
        raise ModelError("the angle must be 360 degrees or less")
    profile = sess.profile(p.get("profile"))
    axis = _axis_obj(k, sess, p["axis"])
    base, direc = work.axis_line(k, axis)
    area, cen = _profile_area_centroid(sess, profile)
    r = geom.point_line_distance(cen, base, direc)
    before = volume(k)
    feats = k.cd.Features.RevolveFeatures
    if full:
        feat = feats.AddFull(profile, axis, op)
    else:
        d = DIRECTIONS[str(p.get("direction") or "positive").lower()]
        feat = feats.AddByAngle(profile, axis, deg(angle), d, op)
    name = finish(k, feat, p, rep)
    after = volume(k)
    expected = area * 2 * math.pi * r * angle / 360.0
    delta = after - before
    if op_name in ("new_body", "join"):
        if op_name == "new_body":
            rep.add(compare(f"revolve {name} volume (Pappus)", expected, delta, max(0.01, 1e-6 * expected), "mm3"))
        else:
            rep.add(flag(f"revolve {name} added material", delta > 1e-6, f"delta {delta:.6g} mm3"))
    elif op_name == "cut":
        rep.add(flag(f"revolve {name} removed material", delta < -1e-6, f"delta {delta:.6g} mm3"))
    if not full:
        topo = k.topo()
        caps = [f for f in topo.faces if f.feature == name and f.type == "plane" and f.normal is not None
                and abs(geom.dot(geom.unit(f.normal), direc)) < 1e-3]
        if len(caps) >= 2:
            a = geom.angle_between(caps[0].normal, caps[1].normal)
            rep.add(compare(f"revolve {name} angle", abs(180 - angle), a, TOL_DEG, "deg",
                            "angle between the two end faces"))
        else:
            rep.add(flag(f"revolve {name} end faces", op_name != "new_body", f"{len(caps)} end faces found"))
    return {"summary": f"revolve {name} {angle:g} deg", "feature": name, "expected_volume_mm3": expected,
            "measured_delta_mm3": delta}


def _path_curves(k, p: dict):
    """Collection of path curves from a sketch (2D or 3D) or from explicit 3D points."""
    if p.get("path_points") is not None:
        pts = p["path_points"]
        if not isinstance(pts, (list, tuple)) or len(pts) < 2:
            raise ModelError("path_points needs at least two [x, y, z] points in mm")
        sk3 = k.cd.Sketches3D.Add()
        sk3.Name = str(p.get("path_name") or sk3.Name)
        prev = None
        total = 0.0
        curves = []
        for a, b in zip(pts[:-1], pts[1:]):
            pa = k.tg.CreatePoint(*(num(c, "path point") / 10 for c in a))
            pb = k.tg.CreatePoint(*(num(c, "path point") / 10 for c in b))
            line = sk3.SketchLines3D.AddByTwoPoints(prev.EndSketchPoint if prev is not None else pa, pb)
            prev = line
            curves.append(line)
            total += geom.dist(tuple(num(c, "p") for c in a), tuple(num(c, "p") for c in b))
        return curves, total
    need(p, "path")
    sess = k.session(str(p["path"]))
    ids = p.get("path_ids") or [i for i, kd in sess.kinds.items() if kd in ("line", "arc", "spline")]
    if not ids:
        raise ModelError(f"sketch {p['path']} has no curves for a path")
    curves = [sess.ref(i) for i in ids]
    total = 0.0
    for i in ids:
        total += _curve_length(sess, i)
    return curves, total


def _curve_length(sess, ident: str) -> float:
    o, kd = sess.ents[ident], sess.kinds[ident]
    if kd == "line":
        a, b = o.StartSketchPoint.Geometry, o.EndSketchPoint.Geometry
        return math.hypot(b.X - a.X, b.Y - a.Y) * 10
    if kd == "arc":
        return abs(o.SweepAngle) * o.Radius * 10
    ev = o.Evaluator
    return ev.GetLengthAtParam(*ev.GetParamExtents()) * 10 if False else _spline_length(o)


def _spline_length(o) -> float:
    ev = o.Geometry.Evaluator if hasattr(o.Geometry, "Evaluator") else o.Evaluator
    lo, hi = ev.GetParamExtents()
    return ev.GetLengthAtParam(lo, hi) * 10


def sweep(k, p: dict, rep: Report) -> dict:
    sess = k.session(p.get("sketch"))
    op_name, op = operation(k, p)
    curves, path_len = _path_curves(k, p)
    profile = sess.profile(p.get("profile"))
    area, _ = _profile_area_centroid(sess, profile)
    taper = num(p["taper"], "taper") if p.get("taper") not in (None, "") else 0.0
    path = k.cd.Features.SweepFeatures.CreatePath(curves[0])
    if path.Count != len(curves):
        raise ModelError(f"the path has {len(curves)} curves but only {path.Count} are connected end to end")
    before = volume(k)
    orient = PARALLEL_TO_PATH if str(p.get("orientation") or "normal").lower().startswith("par") else NORMAL_TO_PATH
    args = (profile, path, op, orient) + ((deg(taper),) if taper else ())
    try:
        feat = k.cd.Features.SweepFeatures.AddUsingPath(*args)
    except Exception as e:
        if type(e).__name__ != "com_error":
            raise
        raise ModelError("Inventor could not sweep along this path; check that it does not turn back on itself "
                         "(an arc given by its centre runs counter-clockwise unless ccw is false) "
                         "and that every bend is wider than the profile") from e
    name = finish(k, feat, p, rep)
    delta = volume(k) - before
    data = {"summary": f"sweep {name}", "feature": name, "path_length_mm": path_len, "profile_area_mm2": area,
            "measured_delta_mm3": delta}
    if not taper and op_name == "new_body":
        expected = area * path_len
        rep.add(compare(f"sweep {name} volume = profile area x path length", expected, delta,
                        max(0.01, 1e-5 * expected), "mm3"))
    elif op_name == "cut":
        rep.add(flag(f"sweep {name} removed material", delta < -1e-6))
    else:
        rep.add(flag(f"sweep {name} added material", delta > 1e-6, f"delta {delta:.6g} mm3"))
    return data


def loft(k, p: dict, rep: Report) -> dict:
    need(p, "sections")
    names = p["sections"]
    if not isinstance(names, (list, tuple)) or len(names) < 2:
        raise ModelError("a loft needs at least two sections (sketch names)")
    op_name, op = operation(k, p)
    coll = k.app.TransientObjects.CreateObjectCollection()
    areas = []
    for n in names:
        s = k.session(str(n))
        prof = s.profile(None)
        coll.Add(prof)
        areas.append(_profile_area_centroid(s, prof)[0])
    before = volume(k)
    feats = k.cd.Features.LoftFeatures
    d = feats.CreateLoftDefinition(coll, op)
    if p.get("closed"):
        d.Closed = True
    if p.get("rails"):
        for rname in p["rails"]:
            rs = k.session(str(rname))
            ids = [i for i, kd in rs.kinds.items() if kd in ("line", "arc", "spline")]
            d.LoftRails.Add(rs.ref(ids[0]))
    feat = feats.Add(d)
    name = finish(k, feat, p, rep)
    delta = volume(k) - before
    topo = k.topo()
    caps = sorted((f for f in topo.faces if f.feature == name and f.type == "plane"), key=lambda f: f.area)
    if op_name == "new_body" and not p.get("closed"):
        got = sorted(f.area for f in caps)[-2:] if len(caps) >= 2 else []
        want = sorted([areas[0], areas[-1]])
        if len(got) == 2:
            rep.add(compare(f"loft {name} end face areas", want, got, 0.01, "mm2"))
        else:
            rep.add(flag(f"loft {name} end faces", False, f"{len(caps)} planar faces created"))
        rep.add(flag(f"loft {name} added volume", delta > 0,
                     f"volume {delta:.6g} mm3, end areas {areas[0]:.6g} / {areas[-1]:.6g}"))
    else:
        rep.add(flag(f"loft {name} changed the body", abs(delta) > 1e-6))
    return {"summary": f"loft {name}", "feature": name, "section_areas_mm2": areas, "measured_delta_mm3": delta}


def rib(k, p: dict, rep: Report) -> dict:
    sess = k.session(p.get("sketch"))
    need(p, "thickness")
    t = positive(p["thickness"], "thickness")
    ids = p.get("curves") or [i for i, kd in sess.kinds.items() if kd in ("line", "arc", "spline")]
    if not ids:
        raise ModelError(f"sketch {sess.name} has no open line, arc or spline for a rib")
    curves = k.app.TransientObjects.CreateObjectCollection()
    for i in ids if isinstance(ids, (list, tuple)) else [ids]:
        curves.Add(sess.ref(i))
    feats = k.cd.Features.RibFeatures
    distance = None if p.get("distance") in (None, "") else positive(p["distance"], "distance")

    def add(reverse: bool):
        d = feats.CreateDefinition(curves, True, reverse, mm(t))
        d.SetThicknessPlane(93953)
        if distance is None:
            d.SetToNextExtent()
        else:
            d.SetFiniteExtent(mm(distance))
        return feats.Add(d)

    before = volume(k)
    asked = p.get("reverse")
    reverse = bool(asked)
    try:
        feat = add(reverse)
    except Exception as e:
        if asked is not None or type(e).__name__ != "com_error":
            raise
        reverse = True
        feat = add(reverse)
    name = finish(k, feat, p, rep)
    rep.add(flag(f"rib {name} added material", volume(k) > before + 1e-6))
    topo = k.topo()
    sides = [f for f in topo.faces if f.feature == name and f.type == "plane"]
    best = None
    for i, a in enumerate(sides):
        for b in sides[i + 1:]:
            if a.normal and b.normal and geom.parallel(a.normal, b.normal, 0.05):
                dd = measure.plane_distance(a, b)
                if best is None or abs(dd - t) < abs(best - t):
                    best = dd
    rep.add(compare(f"rib {name} thickness", t, best))
    return {"summary": f"rib {name} {t:g} mm", "feature": name, "reverse": reverse}


def thicken(k, p: dict, rep: Report) -> dict:
    need(p, "distance")
    t = positive(p["distance"], "distance")
    surfaces = [k.cd.SurfaceBodies.Item(i) for i in range(1, k.cd.SurfaceBodies.Count + 1)
                if not k.cd.SurfaceBodies.Item(i).IsSolid]
    if not surfaces:
        raise ModelError("there is no surface body to thicken")
    idx = int(p.get("body", 1)) - 1
    if idx < 0 or idx >= len(surfaces):
        raise ModelError(f"surface body {idx + 1} does not exist; there are {len(surfaces)}")
    sb = surfaces[idx]
    faces = k.app.TransientObjects.CreateFaceCollection()
    for i in range(1, sb.Faces.Count + 1):
        faces.Add(sb.Faces.Item(i))
    op_name, op = operation(k, p)
    d = SYMMETRIC if str(p.get("direction") or "").lower() == "symmetric" else \
        NEGATIVE if str(p.get("direction") or "").lower() == "negative" else POSITIVE
    before = volume(k)
    feat = k.cd.Features.ThickenFeatures.Add(faces, mm(t), d, op, True, False, True)
    name = finish(k, feat, p, rep)
    topo = k.topo()
    sides = [f for f in topo.faces if f.feature == name and f.type == "plane" and f.normal]
    best = None
    for i, a in enumerate(sides):
        for b in sides[i + 1:]:
            if geom.parallel(a.normal, b.normal, 0.05):
                dd = measure.plane_distance(a, b)
                if best is None or abs(dd - (2 * t if d == SYMMETRIC else t)) < abs(best - t):
                    best = dd
    rep.add(compare(f"thicken {name} thickness", 2 * t if d == SYMMETRIC else t, best))
    return {"summary": f"thicken {name} {t:g} mm", "feature": name}


def combine(k, p: dict, rep: Report) -> dict:
    need(p, "base", "tools", "operation")
    op_name = str(p["operation"]).lower()
    if op_name not in ("join", "cut", "intersect"):
        raise ModelError("combine operation must be join, cut or intersect")
    from core.inventor.enums import OPERATIONS

    solids = measure.solids(k.cd)
    if len(solids) < 2:
        raise ModelError("combine needs at least two solid bodies")

    def body(i):
        i = int(i)
        if i < 1 or i > len(solids):
            raise ModelError(f"body {i} does not exist; there are {len(solids)}")
        return solids[i - 1]

    base = body(p["base"])
    coll = k.app.TransientObjects.CreateObjectCollection()
    tools = p["tools"] if isinstance(p["tools"], (list, tuple)) else [p["tools"]]
    vols = {i: measure.body_volume(solids[i - 1]) for i in range(1, len(solids) + 1)}
    for t in tools:
        coll.Add(body(t))
    total_before = sum(vols.values())
    feat = k.cd.Features.CombineFeatures.Add(base, coll, OPERATIONS[op_name], bool(p.get("keep_tools", False)))
    name = finish(k, feat, p, rep)
    after = measure.solids(k.cd)
    v_after = sum(measure.body_volume(b) for b in after)
    vb = vols[int(p["base"])]
    used = {int(t) for t in tools}
    keep = bool(p.get("keep_tools"))
    rest = sum(v for i, v in vols.items() if i != int(p["base"]) and (keep or i not in used))
    joined = [vb] + [vols[i] for i in used]
    slack = max(1e-6, 2e-6 * total_before)
    if op_name == "join":
        rep.add(flag(f"combine {name} union volume bounds",
                     max(joined) + rest - slack <= v_after <= sum(joined) + rest + slack,
                     f"{v_after:.6g} between {max(joined) + rest:.6g} and {sum(joined) + rest:.6g}"))
        rep.add(flag(f"combine {name} merged bodies", len(after) <= len(solids) - (0 if keep else 1)))
    elif op_name == "cut":
        rep.add(flag(f"combine {name} cut volume bounds", rest - slack <= v_after <= vb + rest + slack,
                     f"{v_after:.6g} between {rest:.6g} and {vb + rest:.6g}"))
    else:
        rep.add(flag(f"combine {name} intersection volume bounds",
                     rest + (slack if rest else 0) < v_after <= min(joined) + rest + slack,
                     f"{v_after:.6g} between {rest:.6g} and {min(joined) + rest:.6g}"))
    return {"summary": f"combine {name} {op_name}", "feature": name, "volume_before_mm3": total_before,
            "volume_after_mm3": v_after}


FEATURES: dict[str, Callable] = {"revolve": revolve, "sweep": sweep, "loft": loft, "rib": rib, "thicken": thicken,
                                 "combine": combine}

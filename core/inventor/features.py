"""Part features by explicit numbers, each one measured after it is built."""
from __future__ import annotations

from typing import Callable

from core.inventor import geom, measure, refs
from core.inventor.checks import Report, TOL_DEG, TOL_MM, compare, flag
from core.inventor.enums import SYMMETRIC
from core.inventor.fcommon import (DIRECTIONS, cap_faces, deg, finish, mm, num, operation, plane_of_sketch, positive,
                                   side_offsets, volume)
from core.inventor.ops import ModelError
from core.inventor.params import strict
from core.inventor.sketches import need


def extrude(k, p: dict, rep: Report) -> dict:
    sess = k.session(p.get("sketch"))
    op_name, op = operation(k, p)
    mode = str(p.get("mode") or ("through" if p.get("through") else "distance")).lower()
    if mode not in ("distance", "symmetric", "asymmetric", "through", "to_face", "to_next"):
        raise ModelError("extrude mode must be distance, symmetric, asymmetric, through, to_face or to_next")
    direction = str(p.get("direction") or "").lower()
    if direction and direction not in ("positive", "negative"):
        raise ModelError("direction must be positive or negative")
    if not direction:
        direction = "negative" if (op_name == "cut" and sess.plane.startswith("face")) else "positive"
    dirc = DIRECTIONS[direction]
    taper = num(p["taper"], "taper") if p.get("taper") not in (None, "") else 0.0
    origin, n = plane_of_sketch(sess)
    before = volume(k)
    profile = sess.profile(p.get("profile"))
    feats = k.cd.Features.ExtrudeFeatures
    d = feats.CreateExtrudeDefinition(profile, op)
    requested = None
    if mode in ("distance", "symmetric", "asymmetric"):
        requested = positive(p.get("distance"), "distance")
        dd = d.SetDistanceExtent
        if mode == "symmetric":
            dd(mm(requested), SYMMETRIC)
        else:
            dd(mm(requested), dirc)
        if mode == "asymmetric":
            second = positive(p.get("distance2"), "distance2")
            d.SetDistanceExtentTwo(mm(second))
        else:
            second = None
    elif mode == "through":
        d.SetThroughAllExtent(SYMMETRIC if direction == "both" else dirc)
        second = None
    elif mode == "to_next":
        d.SetToNextExtent(dirc, k.cd.SurfaceBodies.Item(1))
        second = None
    else:
        need(p, "to")
        target = refs.select_faces(k.topo(), p["to"])
        d.SetToExtent(target.obj, True)
        second = None
    if taper:
        if mode == "symmetric":
            raise ModelError("taper is not supported with a symmetric extent")
        d.TaperAngle = deg(taper)
    feat = feats.Add(d)
    name = finish(k, feat, p, rep)
    after = volume(k)
    if op_name == "cut":
        rep.add(flag("cut removed material", after < before - 1e-6,
                     f"volume {before:.6g} -> {after:.6g} mm3; if nothing was removed try the other direction"))
    elif op_name == "intersect":
        rep.add(flag("intersect changed the body", after <= before + 1e-6))
    else:
        rep.add(flag("extrude added material", after > before + 1e-6, f"volume {before:.6g} -> {after:.6g} mm3"))
    data = {"feature": name, "operation": op_name, "mode": mode, "direction": direction}
    if mode in ("distance", "symmetric", "asymmetric"):
        caps = cap_faces(k, name, n)
        offs = [geom.dot(geom.sub(c.origin, origin), geom.unit(n)) for c in caps]
        if op_name == "cut" and not caps:
            rep.add(flag("extrude depth measurable", False, "no end face was created"))
        else:
            if mode == "distance":
                far = max(abs(o) for o in offs) if offs else None
                if op_name != "cut" and (far is None or abs(far - requested) > TOL_MM):
                    offs = side_offsets(k, name, n, origin) or offs
                    far = max(abs(o) for o in offs) if offs else None
                    data["measured_on"] = "side walls; the end face is flush with another feature"
                rep.add(compare(f"extrude {name} distance", requested, far))
                if offs and direction == "positive" and op_name != "cut":
                    rep.add(compare(f"extrude {name} direction", 1.0, 1.0 if max(offs, key=abs) > 0 else -1.0, 0.0, ""))
            elif mode == "symmetric":
                spread = (max(offs) - min(offs)) if len(offs) >= 2 else None
                rep.add(compare(f"extrude {name} symmetric total", requested, spread))
                if len(offs) == 1:
                    rep.checks.pop()
                    rep.add(compare(f"extrude {name} symmetric half, other side open", requested / 2, abs(offs[0])))
                if len(offs) >= 2:
                    rep.add(compare(f"extrude {name} symmetric balance", 0.0, abs(max(offs) + min(offs))))
            else:
                want = sorted([requested, second])
                got = sorted(abs(o) for o in offs)
                if len(got) >= 2:
                    rep.add(compare(f"extrude {name} asymmetric sides", want, got))
                else:
                    rep.add(compare(f"extrude {name} asymmetric far side", max(want), got[0] if got else None))
            data["measured_mm"] = [round(abs(o), 6) for o in offs]
    if taper:
        sides = [f for f in k.topo().faces if f.feature == name and f.type == "plane"
                 and f.normal is not None and not geom.parallel(f.normal, n, 0.05)]
        got = sorted({round(abs(geom.angle_between(f.normal, n) - 90.0), 6) for f in sides})
        rep.add(compare(f"extrude {name} taper", abs(taper), got[0] if got else None, TOL_DEG, "deg"))
    data["summary"] = f"extrude {name} {op_name} {mode}"
    return data


def fillet(k, p: dict, rep: Report) -> dict:
    need(p, "edges", "radius")
    topo = k.topo()
    edges = refs.select_edges(topo, p["edges"], many=True)
    ff = k.cd.Features.FilletFeatures
    coll = k.app.TransientObjects.CreateEdgeCollection()
    for e in edges:
        coll.Add(e.obj)
    fd = ff.CreateFilletDefinition()
    var = p.get("end_radius")
    if var not in (None, ""):
        r0, r1 = positive(p["radius"], "radius"), positive(var, "end_radius")
        fd.AddVariableRadiusEdgeSet(coll, mm(r0), mm(r1))
        want = sorted({r0, r1})
    else:
        r = positive(p["radius"], "radius")
        fd.AddConstantRadiusEdgeSet(coll, mm(r))
        want = [r]
    before = volume(k)
    feat = ff.Add(fd)
    name = finish(k, feat, p, rep)
    got = measure.fillet_radii(k.topo(), name)
    if var in (None, ""):
        rep.add(compare(f"fillet {name} radius", want[0], got[0] if len(got) == 1 else (got or None)))
    else:
        ends = measure.end_radii(k.topo(), name)
        rep.add(compare(f"fillet {name} end radii", want, ends if len(ends) == 2 else (ends or None)))
    rep.add(flag(f"fillet {name} removed material", volume(k) < before - 1e-9, ""))
    return {"summary": f"fillet {name} r={want}", "feature": name, "edges": [e.id for e in edges],
            "radii_mm": got}


from core.inventor import features_more  # noqa: E402

FEATURES: dict[str, Callable] = {"extrude": extrude, "fillet": fillet}
FEATURES.update(features_more.FEATURES)
from core.inventor import features_shapes  # noqa: E402
FEATURES.update(features_shapes.FEATURES)
from core.inventor import features_edit  # noqa: E402
FEATURES.update(features_edit.FEATURES)


def run(k, p: dict):
    kind = str(p.get("type") or "").lower()
    fn = FEATURES.get(kind)
    if fn is None:
        raise ModelError(f"feature type '{kind}' is unknown; use {', '.join(sorted(FEATURES))}")
    data, rep = k.step(f"{kind}", lambda rep: strict(p, "type", lambda q: fn(k, q, rep)))
    return data, rep

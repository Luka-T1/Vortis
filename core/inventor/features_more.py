"""Hole feature (drilled, counterbore, countersink, threaded) and other dressing features."""
from __future__ import annotations

import math
from typing import Any, Callable

from core.inventor import geom, measure, refs, threads
from core.inventor.checks import Report, TOL_DEG, compare, flag
from core.inventor.enums import HOLE_CBORE, HOLE_CSINK, NEGATIVE, POSITIVE
from core.inventor.fcommon import deg, finish, mm, num, positive, volume
from core.inventor.ops import ModelError
from core.inventor.sketches import need


def _point(k, xyz):
    return k.tg.CreatePoint(*(c / 10 for c in xyz))


def _on_plane(pt, face) -> tuple:
    return geom.project_on_plane(pt, face.origin, face.normal)


def _linear_edge(topo, face: refs.Face, ref: dict):
    """The straight edge of the placement face a distance is measured from."""
    if ref.get("edge") is not None:
        spec = ref["edge"]
        e = refs.select_edges(topo, spec if not isinstance(spec, dict) else dict(spec, of_face={"id": face.id}),
                              many=False)
    elif ref.get("from_face") is not None:
        e = refs.select_edges(topo, {"between": [{"id": face.id}, ref["from_face"]]}, many=False)
    else:
        raise ModelError("each distance needs 'edge' or 'from_face' to measure from")
    if e.type != "line":
        raise ModelError(f"edge {e.id} is not straight, distances to it are not supported")
    if face not in e.faces:
        raise ModelError(f"edge {e.id} does not belong to face {face.id}")
    return e


def _expected_centre(face: refs.Face, e1: refs.Edge, d1: float, e2: refs.Edge, d2: float):
    """Model point on the face at the given perpendicular distances from two straight edges."""
    n = geom.unit(face.normal)
    centre = tuple((face.box[0][i] + face.box[1][i]) / 2 for i in range(3))
    rows = []
    for e, d in ((e1, d1), (e2, d2)):
        inward = geom.cross(n, e.direction)
        if geom.dot(inward, geom.sub(centre, e.start)) < 0:
            inward = geom.mul(inward, -1)
        rows.append((geom.unit(inward), geom.dot(geom.unit(inward), e.start) + d))
    (a, ra), (b, rb) = rows
    det_xx, det_xy, det_yy = geom.dot(a, a), geom.dot(a, b), geom.dot(b, b)
    det = det_xx * det_yy - det_xy ** 2
    if abs(det) < 1e-9:
        raise ModelError("the two reference edges are parallel; use two edges that cross")
    s = (ra * det_yy - rb * det_xy) / det
    t = (rb * det_xx - ra * det_xy) / det
    p = geom.add(geom.mul(a, s), geom.mul(b, t))
    return _on_plane(geom.add(p, geom.mul(n, geom.dot(n, geom.sub(face.origin, p)))), face)


def _tap_info(k, t: dict, depth, through: bool):
    if not isinstance(t, dict):
        raise ModelError("thread needs {'size': 'M6', 'pitch': 'coarse|fine|mm', 'class': '6H'}")
    need(t, "size")
    size, pitch, desig = threads.designation(t["size"], t.get("pitch", "coarse"))
    cls = str(t.get("class") or "6H")
    threads.validate(k.app, True, desig, size, cls)
    full = str(t.get("depth", "full")).lower() in ("full", "")
    tdepth = None if full else positive(t["depth"], "thread depth")
    hf = k.cd.Features.HoleFeatures
    right = not bool(t.get("left_handed"))
    if tdepth is None:
        info = hf.CreateTapInfo(right, threads.THREAD_TYPE, desig, cls, True)
    else:
        info = hf.CreateTapInfo(right, threads.THREAD_TYPE, desig, cls, False, mm(tdepth) if False else tdepth / 10)
    return info, {"size": size, "pitch": pitch, "designation": desig, "class": cls, "depth": tdepth}


def _axis_at(h: dict, face: refs.Face):
    u = h["axis_dir"]
    base = h["axis_point_mm"]
    t = geom.dot(geom.sub(face.origin, base), face.normal) / geom.dot(u, face.normal)
    return geom.add(base, geom.mul(u, t))


def hole(k, p: dict, rep: Report) -> dict:
    topo = k.topo()
    need(p, "face", "positions")
    face = refs.select_faces(topo, p["face"])
    if face.type != "plane":
        raise ModelError(f"face {face.id} is not planar, a hole needs a flat face")
    kind = str(p.get("kind") or "drilled").lower()
    if kind not in ("drilled", "cbore", "csink"):
        raise ModelError("hole kind must be drilled, cbore or csink")
    tspec = p.get("thread")
    tap = tinfo = None
    if tspec:
        tap, tinfo = _tap_info(k, tspec, p.get("depth"), False)
        diameter = None
    else:
        diameter = positive(p.get("diameter"), "diameter")
    depth_raw = str(p.get("depth", "")).lower()
    through = bool(p.get("through")) or depth_raw in ("through", "all", "kroz")
    depth = None
    if not through:
        if p.get("depth") in (None, ""):
            raise ModelError("missing depth; give a depth in mm or through")
        depth = positive(p["depth"], "depth")
    cb_d = cb_h = cs_d = cs_a = None
    if kind == "cbore":
        cb_d, cb_h = positive(p.get("cbore_diameter"), "cbore_diameter"), positive(p.get("cbore_depth"), "cbore_depth")
        if diameter is not None and cb_d <= diameter:
            raise ModelError("the counterbore diameter must be larger than the hole diameter")
    if kind == "csink":
        cs_d, cs_a = positive(p.get("csink_diameter"), "csink_diameter"), positive(p.get("csink_angle"), "csink_angle")
        if cs_a >= 180:
            raise ModelError("the countersink angle must be below 180 degrees")
    positions = p["positions"]
    if not isinstance(positions, (list, tuple)) or not positions:
        raise ModelError("positions needs at least one entry")
    hf = k.cd.Features.HoleFeatures
    d_arg = tap if tap is not None else mm(diameter) if False else (diameter / 10 if diameter else None)
    dirn = NEGATIVE if str(p.get("direction") or "positive").lower() == "negative" else POSITIVE

    def add(placement):
        dia = tap if tap is not None else diameter / 10
        if kind == "drilled":
            if through:
                return hf.AddDrilledByThroughAllExtent(placement, dia, dirn)
            return hf.AddDrilledByDistanceExtent(placement, dia, depth / 10, dirn, True)
        if kind == "cbore":
            if through:
                return hf.AddCBoreByThroughAllExtent(placement, dia, dirn, cb_d / 10, cb_h / 10)
            return hf.AddCBoreByDistanceExtent(placement, dia, depth / 10, dirn, cb_d / 10, cb_h / 10, True)
        if through:
            return hf.AddCSinkByThroughAllExtent(placement, dia, dirn, cs_d / 10, math.radians(cs_a))
        return hf.AddCSinkByDistanceExtent(placement, dia, depth / 10, dirn, cs_d / 10, math.radians(cs_a), True)

    before = volume(k)
    made, expected = [], []
    at_points = []
    for pos in positions:
        if not isinstance(pos, dict):
            raise ModelError("each position must be an object")
        if pos.get("from") is not None:
            refs_ = pos["from"]
            if not isinstance(refs_, (list, tuple)) or len(refs_) != 2:
                raise ModelError("'from' needs exactly two entries: edge/from_face with a distance each")
            e1, e2 = _linear_edge(topo, face, refs_[0]), _linear_edge(topo, face, refs_[1])
            d1, d2 = num(refs_[0].get("distance"), "distance"), num(refs_[1].get("distance"), "distance")
            if d1 < 0 or d2 < 0:
                raise ModelError("distances from edges must not be negative")
            centre = _expected_centre(face, e1, d1, e2, d2)
            ph = hf.CreateLinearPlacementDefinition(face.obj, e1.obj, d1 / 10, e2.obj, d2 / 10, _point(k, centre))
            feat = add(ph)
            made.append(feat)
            expected.append({"centre": centre, "edges": [(e1, d1), (e2, d2)]})
        elif pos.get("concentric") is not None:
            e = refs.select_edges(topo, pos["concentric"], many=False)
            if e.type not in ("circle", "arc"):
                raise ModelError("concentric needs a circular edge")
            ph = hf.CreateConcentricPlacementDefinition(face.obj, e.obj)
            feat = add(ph)
            made.append(feat)
            expected.append({"centre": e.center, "edges": []})
        elif pos.get("at") is not None:
            at = pos["at"]
            if not isinstance(at, (list, tuple)) or len(at) != 3:
                raise ModelError("'at' needs [x, y, z] in model mm")
            at_points.append(tuple(num(c, "at") for c in at))
        else:
            raise ModelError("a position needs 'from' (two edges), 'concentric' (a circular edge) or 'at' [x, y, z]")
    if at_points:
        tgt = face.obj
        sk = k.cd.Sketches.Add(tgt)
        pts = k.app.TransientObjects.CreateObjectCollection()
        for q in at_points:
            qp = sk.ModelToSketchSpace(_point(k, _on_plane(q, face)))
            pts.Add(sk.SketchPoints.Add(qp, True))
        sk.Visible = False
        ph = hf.CreateSketchPlacementDefinition(pts)
        feat = add(ph)
        made.append(feat)
        for q in at_points:
            expected.append({"centre": _on_plane(q, face), "edges": []})
    names = []
    for i, feat in enumerate(made):
        if p.get("name"):
            feat.Name = str(p["name"]) if len(made) == 1 else f"{p['name']}_{i + 1}"
        names.append(finish(k, feat, {}, rep))
    topo2 = k.topo()
    found = []
    for nm in names:
        found += [f for f in topo2.faces if f.feature == nm and f.type == "cylinder" and f.concave]
    holes = [measure.hole_data(f) for f in found]
    main = [h for h in holes if diameter is None or abs(h["diameter_mm"] - (cb_d or -1)) > 1e-6 or kind != "cbore"]
    if tinfo is None:
        want_d = diameter
        pool = sorted(holes, key=lambda h: h["diameter_mm"])
        cyl = [h for h in holes if abs(h["diameter_mm"] - want_d) <= 0.01] or pool[:1]
        rep.add(compare("hole count", float(len(expected)), float(len(cyl)), 0.0, ""))
        for h in cyl:
            rep.add(compare(f"hole {h['face']} diameter", want_d, h["diameter_mm"]))
    else:
        smallest = sorted(holes, key=lambda h: h["diameter_mm"])
        cyl = [h for h in smallest if h["diameter_mm"] <= tinfo["size"] + 1e-6][: len(expected)] or smallest[: len(expected)]
        rep.add(compare("threaded hole count", float(len(expected)), float(len(cyl)), 0.0, ""))
    used = set()
    for ex in expected:
        best = min(cyl, key=lambda h: geom.dist(_axis_at(h, face), ex["centre"])) if cyl else None
        if best is None:
            continue
        pos = _axis_at(best, face)
        rep.add(compare(f"hole {best['face']} position", list(ex["centre"]), list(pos)))
        for e, d in ex["edges"]:
            got = geom.point_line_distance(pos, e.start, e.direction)
            rep.add(compare(f"hole {best['face']} distance from edge {e.id}", d, got))
        if depth is not None:
            rep.add(compare(f"hole {best['face']} depth", depth, best["depth_mm"]))
        else:
            rep.add(flag(f"hole {best['face']} through", bool(best["through"]), "both ends open"))
    rep.add(flag("hole removed material", volume(k) < before - 1e-9))
    data: dict[str, Any] = {"features": names, "holes": [{"face": h["face"], "diameter_mm": h["diameter_mm"],
                                                           "axis_point_mm": h["axis_point_mm"],
                                                           "depth_mm": h["depth_mm"]} for h in holes]}
    if kind == "cbore":
        wide = [f for f in found if abs(2 * f.radius - cb_d) <= 0.01]
        rep.add(compare("counterbore diameter", cb_d, 2 * wide[0].radius if wide else None))
        if wide:
            hh = measure.hole_data(wide[0])
            rep.add(compare("counterbore depth", cb_h, hh["depth_mm"]))
    if kind == "csink":
        cones = [f for f in topo2.faces if f.feature in names and f.type == "cone"]
        if cones:
            rep.add(compare("countersink angle", cs_a, 2 * cones[0].half_angle, TOL_DEG, "deg"))
            top = max((e.radius for e in cones[0].edges if e.radius is not None), default=None)
            rep.add(compare("countersink diameter", cs_d, None if top is None else 2 * top))
        else:
            rep.add(flag("countersink cone created", False))
    if tspec:
        data["thread"] = []
        for nm, feat in zip(names, made):
            td = measure.thread_data(feat)
            data["thread"].append(td)
            rep.add(flag(f"thread {nm} designation", str(td.get("ThreadDesignation")) == tinfo["designation"],
                         f"{td.get('ThreadDesignation')}"))
            rep.add(flag(f"thread {nm} class", str(td.get("Class")) == tinfo["class"], f"{td.get('Class')}"))
            if tinfo["depth"] is not None:
                rep.add(compare(f"thread {nm} depth", tinfo["depth"], td.get("ThreadDepth")))
        for h in cyl:
            lo = tinfo["size"] - 1.3 * tinfo["pitch"] - 0.01
            rep.add(flag(f"threaded hole {h['face']} diameter in thread range", lo <= h["diameter_mm"] <= tinfo["size"] + 0.01,
                         f"measured {h['diameter_mm']:.4f} for M{tinfo['size']}x{tinfo['pitch']}"))
    data["summary"] = f"hole {', '.join(names)}"
    return data


FEATURES: dict[str, Callable] = {"hole": hole}

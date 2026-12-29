"""Work planes, axes and points by explicit numbers, named for reuse."""
from __future__ import annotations

import math
from typing import Any

from core.inventor import geom, refs
from core.inventor.checks import Report, TOL_DEG, compare, flag
from core.inventor.enums import ORIGIN_AXES, ORIGIN_PLANES
from core.inventor.ops import ModelError
from core.inventor.params import strict
from core.inventor.sketches import need


def _num(v: Any, what: str) -> float:
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError) as e:
        raise ModelError(f"{what} '{v}' is not a number") from e


def _p3(v: Any, what: str):
    if not isinstance(v, (list, tuple)) or len(v) != 3:
        raise ModelError(f"{what} needs [x, y, z] in mm")
    return tuple(_num(c, what) for c in v)


def get(k, name: str):
    if name in k.work:
        return k.work[name]
    low = name.lower()
    if low in ORIGIN_PLANES:
        return k.cd.WorkPlanes.Item(ORIGIN_PLANES[low])
    if low in ORIGIN_AXES:
        return k.cd.WorkAxes.Item(ORIGIN_AXES[low])
    if low == "origin":
        return k.cd.WorkPoints.Item(1)
    raise ModelError(f"work geometry '{name}' does not exist; named: {', '.join(k.work) or 'none'}")


def plane(k, ref: Any):
    """A work plane or planar face from a name, {'face': selector} or a face selector."""
    if isinstance(ref, str) and not _is_face_id(ref) and ref.lower() not in ("top", "bottom", "left", "right", "front", "back"):
        return get(k, ref)
    if isinstance(ref, dict) and "work" in ref:
        return get(k, str(ref["work"]))
    spec = ref["face"] if isinstance(ref, dict) and "face" in ref else ref
    f = refs.select_faces(k.topo(), spec)
    if f.type != "plane":
        raise ModelError(f"face {f.id} is not planar")
    return f.obj


def _is_face_id(s: str) -> bool:
    return len(s) > 1 and s[0] == "f" and s[1:].isdigit()


def axis_entity(k, ref: Any):
    """Something usable as an axis: a work axis, a linear edge, or the axis of a cylindrical face."""
    if isinstance(ref, str):
        if len(ref) > 1 and ref[0] == "e" and ref[1:].isdigit():
            return refs.select_edges(k.topo(), {"id": ref}, many=False).obj
        return get(k, ref)
    if isinstance(ref, dict):
        if "work" in ref:
            return get(k, str(ref["work"]))
        if "edge" in ref:
            e = refs.select_edges(k.topo(), ref["edge"], many=False)
            if e.type != "line":
                raise ModelError("an axis from an edge needs a straight edge")
            return e.obj
        if "cylinder" in ref or "face" in ref:
            f = refs.select_faces(k.topo(), ref.get("cylinder") or ref["face"])
            if f.type != "cylinder":
                raise ModelError(f"face {f.id} is not a cylinder")
            return k.cd.WorkAxes.AddByRevolvedFace(f.obj, True)
    raise ModelError(f"axis {ref!r} is not understood; give 'x', 'y', 'z', a named axis, or edge/cylinder")


def sketch_target(k, p: dict):
    """Planar entity a sketch lives on, with a label for reporting."""
    if p.get("face") is not None:
        f = refs.select_faces(k.topo(), p["face"])
        if f.type != "plane":
            raise ModelError(f"face {f.id} is not planar, a sketch needs a flat face")
        return f.obj, f"face {f.id}"
    if p.get("work_plane") is not None:
        return get(k, str(p["work_plane"])), f"work plane {p['work_plane']}"
    if isinstance(p.get("plane"), dict):
        ref = p["plane"]
        return sketch_target(k, {"work_plane": ref["work"]} if "work" in ref else {"face": ref.get("face", ref)})
    name = str(p.get("plane") or "").lower()
    if not name:
        raise ModelError("missing plane: say xy, xz, yz, a face selector or a named work plane")
    if name in ORIGIN_PLANES:
        base = k.cd.WorkPlanes.Item(ORIGIN_PLANES[name])
        if p.get("offset") not in (None, "", 0, "0"):
            off = _num(p["offset"], "offset")
            wp = k.cd.WorkPlanes.AddByPlaneAndOffset(base, off / 10, False)
            wp.Visible = False
            return wp, f"{name} offset {off:g}"
        return base, name
    own = str(p["plane"])       # work geometry keeps the letters it was named with
    name = own if own in k.work else name
    return get(k, name), f"work plane {name}"


def _plane_geom(wp):
    g = wp.Plane
    return geom.tup(g.RootPoint), geom.vec(g.Normal)


def _name(k, obj, p: dict, default: str) -> str:
    name = str(p.get("name") or "").strip()
    if not name:
        return default
    if name in k.work or name.lower() in list(ORIGIN_PLANES) + list(ORIGIN_AXES) + ["origin"]:
        raise ModelError(f"the name '{name}' is already used by other work geometry")
    obj.Name = name
    return name


def _plane_data(wp) -> dict:
    o, n = _plane_geom(wp)
    return {"origin_mm": [round(v, 6) for v in o], "normal": [round(v, 6) for v in n]}


def make_plane(k, p: dict, rep: Report) -> dict:
    method = str(p.get("method") or "").lower()
    wps = k.cd.WorkPlanes
    if method == "offset":
        need(p, "from", "distance")
        base = plane(k, p["from"])
        d = _num(p["distance"], "distance")
        wp = wps.AddByPlaneAndOffset(base, d / 10, False)
        o0, n0 = _face_or_plane(base)
        o1, n1 = _plane_geom(wp)
        rep.add(compare("work plane offset", abs(d), abs(geom.dot(geom.sub(o1, o0), geom.unit(n0)))))
        rep.add(flag("work plane parallel to base", geom.parallel(n0, n1, 0.001)))
    elif method == "angle":
        need(p, "about", "from", "angle")
        axis = axis_entity(k, p["about"])
        base = plane(k, p["from"])
        ang = _num(p["angle"], "angle")
        wp = wps.AddByLinePlaneAndAngle(axis, base, f"{ang:.10g} deg", False)
        _, n0 = _face_or_plane(base)
        _, n1 = _plane_geom(wp)
        got = geom.angle_between(n0, n1)
        c = compare("work plane angle", abs(ang), got, TOL_DEG, "deg")
        if not c.ok:
            alt = compare(c.step, abs(ang), 180.0 - got, TOL_DEG, "deg", "supplementary")
            c = alt if alt.ok else c
        rep.add(c)
    elif method == "three_points":
        pts = p.get("points")
        if not isinstance(pts, (list, tuple)) or len(pts) != 3:
            raise ModelError("three_points needs 'points': three [x, y, z] in mm")
        wpts = [k.cd.WorkPoints.AddFixed(k.tg.CreatePoint(*(c / 10 for c in _p3(q, "point"))), False) for q in pts]
        for w in wpts:
            w.Visible = False
        wp = wps.AddByThreePoints(wpts[0], wpts[1], wpts[2], False)
        o, n = _plane_geom(wp)
        for q in pts:
            rep.add(compare("point on work plane", 0.0, abs(geom.dot(geom.sub(_p3(q, "p"), o), geom.unit(n)))))
    elif method == "midplane":
        need(p, "between")
        pair = p["between"]
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ModelError("midplane needs between: two planar faces or work planes")
        a, b = plane(k, pair[0]), plane(k, pair[1])
        oa, na = _face_or_plane(a)
        ob, nb = _face_or_plane(b)
        if not geom.parallel(na, nb, 0.01):
            raise ModelError("midplane needs two parallel planes")
        gap = geom.dot(geom.sub(ob, oa), geom.unit(na))
        wp = wps.AddByPlaneAndOffset(a, gap / 20, False)
        o, n = _plane_geom(wp)
        da = abs(geom.dot(geom.sub(o, oa), geom.unit(na)))
        db = abs(geom.dot(geom.sub(o, ob), geom.unit(na)))
        rep.add(compare("midplane distance to first", abs(gap) / 2, da))
        rep.add(compare("midplane distance to second", abs(gap) / 2, db))
    elif method == "tangent":
        need(p, "to")
        f = refs.select_faces(k.topo(), p["to"])
        if f.type not in ("cylinder", "cone", "sphere", "torus"):
            raise ModelError(f"face {f.id} is not curved")
        if p.get("from") is not None:
            base = plane(k, p["from"])
            at = p.get("at") or [sum(c) / 2 for c in zip(*f.box)]
            wp = wps.AddByPlaneAndTangent(base, f.obj, k.tg.CreatePoint(*(c / 10 for c in _p3(at, "at"))), False)
        else:
            raise ModelError("tangent needs 'from': a plane the new plane starts from (parallel/angled reference)")
        o, n = _plane_geom(wp)
        if f.axis is not None and f.radius is not None:
            axis_dist = geom.point_line_distance(o, f.origin, f.axis)
            rep.add(compare("tangent plane distance from axis", f.radius, axis_dist))
    elif method == "normal_to_curve":
        need(p, "curve", "at")
        e = refs.select_edges(k.topo(), p["curve"], many=False)
        at = _p3(p["at"], "at")
        pt = k.cd.WorkPoints.AddByCurveAndEntity(e.obj, e.obj, k.tg.CreatePoint(*(c / 10 for c in at)), False) \
            if False else k.cd.WorkPoints.AddFixed(k.tg.CreatePoint(*(c / 10 for c in at)), False)
        pt.Visible = False
        wp = wps.AddByNormalToCurve(e.obj, pt, False)
        o, n = _plane_geom(wp)
        if e.direction is not None:
            rep.add(compare("normal-to-curve plane direction", 0.0,
                            min(geom.angle_between(n, e.direction), 180 - geom.angle_between(n, e.direction)),
                            TOL_DEG, "deg"))
    else:
        raise ModelError("plane method must be offset, angle, three_points, midplane, tangent or normal_to_curve")
    wp.Visible = bool(p.get("visible", False))
    name = _name(k, wp, p, wp.Name)
    k.work[name] = wp
    return {"summary": f"work plane {name}", "name": name, "kind": "plane", **_plane_data(wp)}


def _face_or_plane(obj):
    if hasattr(obj, "SurfaceType"):
        g = obj.Geometry
        n = geom.vec(g.Normal)
        if obj.IsParamReversed:
            n = geom.mul(n, -1)
        return geom.tup(g.RootPoint), n
    return _plane_geom(obj)


def make_axis(k, p: dict, rep: Report) -> dict:
    method = str(p.get("method") or "").lower()
    was = k.cd.WorkAxes
    if method == "edge":
        need(p, "edge")
        e = refs.select_edges(k.topo(), p["edge"], many=False)
        ax = was.AddByLine(e.obj, False) if e.type == "line" else was.AddByAnalyticEdge(e.obj, False)
    elif method == "two_points":
        pts = p.get("points")
        if not isinstance(pts, (list, tuple)) or len(pts) != 2:
            raise ModelError("two_points needs 'points': two [x, y, z] in mm")
        wp = [k.cd.WorkPoints.AddFixed(k.tg.CreatePoint(*(c / 10 for c in _p3(q, "point"))), False) for q in pts]
        for w in wp:
            w.Visible = False
        ax = was.AddByTwoPoints(wp[0], wp[1], False)
        d = geom.sub(_p3(pts[1], "p"), _p3(pts[0], "p"))
        _check_axis(ax, _p3(pts[0], "p"), d, rep)
    elif method == "cylinder":
        need(p, "face")
        f = refs.select_faces(k.topo(), p["face"])
        if f.type != "cylinder":
            raise ModelError(f"face {f.id} is not a cylinder")
        ax = was.AddByRevolvedFace(f.obj, False)
        _check_axis(ax, f.origin, f.axis, rep)
    elif method == "plane_intersection":
        need(p, "planes")
        pair = p["planes"]
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ModelError("plane_intersection needs planes: two planes")
        a, b = plane(k, pair[0]), plane(k, pair[1])
        ax = was.AddByTwoPlanes(a, b, False)
        _, na = _face_or_plane(a)
        _, nb = _face_or_plane(b)
        try:
            d = geom.cross(na, nb)
            _check_axis(ax, None, d, rep)
        except ValueError:
            raise ModelError("the two planes are parallel")
    else:
        raise ModelError("axis method must be edge, two_points, cylinder or plane_intersection")
    ax.Visible = bool(p.get("visible", False))
    name = _name(k, ax, p, ax.Name)
    k.work[name] = ax
    return {"summary": f"work axis {name}", "name": name, "kind": "axis"}


def _check_axis(ax, through, direction, rep: Report) -> None:
    g = ax.Line
    base = geom.tup(g.RootPoint)
    d = geom.vec(g.Direction)
    ang = geom.angle_between(d, direction)
    rep.add(compare("work axis direction", 0.0, min(ang, 180 - ang), TOL_DEG, "deg"))
    if through is not None:
        rep.add(compare("work axis passes through point", 0.0, geom.point_line_distance(through, base, d)))


def make_point(k, p: dict, rep: Report) -> dict:
    method = str(p.get("method") or "coordinates").lower()
    wps = k.cd.WorkPoints
    if method == "coordinates":
        need(p, "at")
        at = _p3(p["at"], "at")
        wp = wps.AddFixed(k.tg.CreatePoint(*(c / 10 for c in at)), False)
        rep.add(compare("work point position", list(at), list(geom.tup(wp.Point))))
    elif method == "midpoint":
        need(p, "edge")
        e = refs.select_edges(k.topo(), p["edge"], many=False)
        wp = wps.AddByMidPoint(e.obj, False)
        mid = geom.mul(geom.add(e.start, e.end), 0.5)
        rep.add(compare("work point at edge midpoint", list(mid), list(geom.tup(wp.Point))))
    else:
        raise ModelError("point method must be coordinates or midpoint")
    wp.Visible = bool(p.get("visible", False))
    name = _name(k, wp, p, wp.Name)
    k.work[name] = wp
    return {"summary": f"work point {name}", "name": name, "kind": "point",
            "at_mm": [round(v, 6) for v in geom.tup(wp.Point)]}


def run(k, p: dict):
    kind = str(p.get("kind") or "").lower()
    maker = {"plane": make_plane, "axis": make_axis, "point": make_point}.get(kind)
    if maker is None:
        raise ModelError("work kind must be plane, axis or point")
    data, rep = k.step(f"work {kind}", lambda rep: strict(p, "kind", lambda q: maker(k, q, rep)))
    return data, rep


def axis_line(k, obj):
    """(base point, unit direction) of a work axis, a straight edge or a sketch line, in model mm."""
    if hasattr(obj, "StartSketchPoint"):
        sk = obj.Parent
        a = geom.tup(sk.SketchToModelSpace(obj.StartSketchPoint.Geometry))
        b = geom.tup(sk.SketchToModelSpace(obj.EndSketchPoint.Geometry))
        return a, geom.unit(geom.sub(b, a))
    if hasattr(obj, "StartVertex"):
        a, b = geom.tup(obj.StartVertex.Point), geom.tup(obj.StopVertex.Point)
        return a, geom.unit(geom.sub(b, a))
    g = obj.Line
    return geom.tup(g.RootPoint), geom.unit(geom.vec(g.Direction))

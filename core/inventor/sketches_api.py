"""The 'sketch' action: open a sketch on a plane, face or work plane and fill it by numbers."""
from __future__ import annotations

from typing import Any

from core.inventor import geom, measure, refs, work
from core.inventor.checks import Report, compare, flag, TOL_DEG
from core.inventor.ops import ModelError
from core.inventor.sketches import SketchSession, need

GEOMETRY = ("line", "polyline", "arc", "circle", "rect", "slot", "polygon", "spline", "point")
OPS = GEOMETRY + ("new", "select", "constrain", "dimension", "edit_dim", "construction", "project", "status",
                  "geometry", "close")


def _describe_plane(app, sk) -> dict:
    tg = app.TransientGeometry
    o = sk.SketchToModelSpace(tg.CreatePoint2d(0, 0))
    x = sk.SketchToModelSpace(tg.CreatePoint2d(1, 0))
    y = sk.SketchToModelSpace(tg.CreatePoint2d(0, 1))
    origin = geom.tup(o)
    xd = geom.unit(geom.sub(geom.tup(x), origin))
    yd = geom.unit(geom.sub(geom.tup(y), origin))
    return {"origin_mm": [round(v, 6) for v in origin], "x_dir": [round(v, 6) for v in xd],
            "y_dir": [round(v, 6) for v in yd], "normal": [round(v, 6) for v in geom.cross(xd, yd)]}


def _new(k, p: dict) -> dict:
    target, label = work.sketch_target(k, p)
    sk = k.cd.Sketches.Add(target)
    name = str(p.get("name") or sk.Name)
    if p.get("name"):
        if name in k.sketches or any(k.cd.Sketches.Item(i).Name == name for i in range(1, k.cd.Sketches.Count)):
            raise ModelError(f"a sketch named '{name}' already exists")
        sk.Name = name
    coords = str(p.get("coords") or "sketch").lower()
    if coords not in ("sketch", "model"):
        raise ModelError("coords must be sketch or model")
    sess = SketchSession(k.app, k.cd, sk, name, coords, label)
    sess.origin()
    k.sketches[name] = sess
    k.current = name
    frame = _describe_plane(k.app, sk)
    return {"sketch": name, "plane": label, "coords": coords, **frame}


def _op(k, o: dict) -> dict:
    op = str(o.get("op") or "").lower()
    if op not in OPS:
        raise ModelError(f"sketch op '{op}' is unknown; use {', '.join(OPS)}")
    if op == "new":
        return _new(k, o)
    if op == "select":
        need(o, "sketch")
        k.session(str(o["sketch"]))
        k.current = str(o["sketch"])
        return {"sketch": k.current}
    s = k.session(o.get("sketch"))
    if op == "close":
        k.current = None
        return s.status()
    if op == "status":
        return s.status()
    if op == "geometry":
        return {"entities": s.entity_geometry()}
    if op == "project":
        return s.project(_projection_source(k, o))
    return getattr(s, {"edit_dim": "edit_dim", "dimension": "dimension", "constrain": "constrain"}.get(op, op))(o)


def _projection_source(k, o: dict):
    topo = k.topo()
    if o.get("edge") is not None:
        return refs.select_edges(topo, o["edge"], many=False).obj
    if o.get("face") is not None:
        return [e.obj for e in refs.select_faces(topo, o["face"]).edges]
    if o.get("work") is not None:
        return work.get(k, str(o["work"]))
    if o.get("origin"):
        return k.cd.WorkPoints.Item(1)
    raise ModelError("project needs edge, face, work or origin")


def run(k, p: dict):
    ops_list = p.get("ops")
    if ops_list is None:
        ops_list = [p]
    if not isinstance(ops_list, (list, tuple)) or not ops_list:
        raise ModelError("sketch needs an op or a list of ops")
    marks = {n: s.mark() for n, s in k.sketches.items()}
    results: list[dict] = []

    def body(rep: Report):
        for o in ops_list:
            if not isinstance(o, dict):
                raise ModelError("each sketch op must be an object")
            r = _op(k, o)
            r["op"] = o.get("op")
            if o.get("op") == "dimension" and r.get("measured") is not None and not o.get("driven"):
                unit = "deg" if r.get("kind") == "angle" else "mm"
                req = float(str(o["value"]).replace(",", ".")) if _isnum(o["value"]) else None
                if req is not None:
                    c = compare(f"sketch dim {r['id']} ({r.get('kind')})", req, r["measured"],
                                TOL_DEG if unit == "deg" else 0.01, unit)
                    if not c.ok and unit == "deg":
                        alt = compare(c.step, req, 180.0 - r["measured"], TOL_DEG, unit, "supplementary angle")
                        c = alt if alt.ok else c
                    rep.add(c)
            results.append(r)
        sess = k.sketches.get(k.current) if k.current else None
        if sess is not None and any(str(o.get("op")) in ("dimension", "constrain", "close", "status") for o in ops_list):
            st = sess.status()
            results.append({"op": "status", **st})
        return results

    try:
        out, rep = k.step("sketch", body)
    except Exception:
        for n, m in marks.items():
            if n in k.sketches:
                k.sketches[n].restore(m)
        raise
    last_new = next((r for r in out if r.get("op") == "new"), None)
    summary = f"sketch {k.current or ''}: {len(out)} op(s)"
    if last_new:
        summary = f"sketch {last_new['sketch']} on {last_new['plane']}"
    return {"summary": summary, "results": out}, rep


def _isnum(v) -> bool:
    try:
        float(str(v).replace(",", "."))
        return True
    except ValueError:
        return False

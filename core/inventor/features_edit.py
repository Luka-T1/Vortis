"""Chamfer, shell, draft, patterns, external thread and feature edits."""
from __future__ import annotations

import math
from typing import Callable

from core.inventor import geom, measure, refs, threads
from core.inventor.checks import Report, compare, flag
from core.inventor.fcommon import deg, finish, mm, num, positive, volume
from core.inventor.ops import ModelError
from core.inventor.sketches import need


def _edge_collection(k, spec):
    topo = k.topo()
    edges = refs.select_edges(topo, spec, many=True)
    if not edges:
        raise ModelError("the edge selection matched nothing")
    coll = k.app.TransientObjects.CreateEdgeCollection()
    for e in edges:
        coll.Add(e.obj)
    return edges, coll


def chamfer(k, p: dict, rep: Report) -> dict:
    need(p, "edges")
    mode = str(p.get("mode") or ("two_distances" if p.get("distance2") is not None else
                                  "distance_angle" if p.get("angle") is not None else "distance")).lower()
    d1 = positive(p.get("distance"), "distance")
    d2 = d1
    ang = None
    if mode == "two_distances":
        d2 = positive(p.get("distance2"), "distance2")
    elif mode == "distance_angle":
        ang = positive(p.get("angle"), "angle")
        if ang >= 90:
            raise ModelError("the chamfer angle must be below 90 degrees")
        d2 = d1 * math.tan(math.radians(ang))
    elif mode != "distance":
        raise ModelError("chamfer mode: distance, two_distances or distance_angle")
    edges, coll = _edge_collection(k, p["edges"])
    if any(e.type != "line" for e in edges):
        raise ModelError("chamfer measurement supports straight edges only")
    before = volume(k)
    feats = k.cd.Features.ChamferFeatures
    if mode == "distance":
        feat = feats.AddUsingDistance(coll, mm(d1))
    elif mode == "two_distances":
        feat = feats.AddUsingTwoDistances(coll, edges[0].faces[0].obj, mm(d1), mm(d2))
    else:
        feat = feats.AddUsingDistanceAndAngle(coll, edges[0].faces[0].obj, mm(d1), deg(ang))
    name = finish(k, feat, p, rep)
    removed = before - volume(k)
    length = sum(e.length for e in edges)
    want = 0.5 * d1 * d2 * length
    rep.add(compare(f"chamfer {name} removed volume", want, removed, max(0.01, 1e-4 * want), "mm3",
                    "triangular cross-section x edge length (straight edges, no corner overlap)"))
    return {"summary": f"chamfer {name} {d1:g} x {d2:g}", "feature": name, "edges": len(edges)}


def shell(k, p: dict, rep: Report) -> dict:
    need(p, "thickness")
    t = positive(p["thickness"], "thickness")
    topo = k.topo()
    opens = refs.select_faces(topo, p["open_faces"], many=True) if p.get("open_faces") else []
    coll = k.app.TransientObjects.CreateFaceCollection()
    for f in opens:
        coll.Add(f.obj)
    d = {"inside": 41217, "outside": 41218, "both": 41219}[str(p.get("direction") or "inside").lower()]
    before = volume(k)
    sd = k.cd.Features.ShellFeatures.CreateShellDefinition(coll, mm(t), d)
    feat = k.cd.Features.ShellFeatures.Add(sd)
    name = finish(k, feat, p, rep)
    rep.add(flag(f"shell {name} removed material", volume(k) < before - 1e-6))
    topo2 = k.topo()
    made = [f for f in topo2.faces if f.feature == name and f.type == "plane" and f.normal]
    best = None
    for f in made:
        for g in topo2.faces:
            if g is f or g.type != "plane" or not g.normal:
                continue
            if geom.parallel(f.normal, g.normal, 0.05) and geom.dot(f.normal, g.normal) < 0:
                dd = measure.plane_distance(f, g)
                if dd > 1e-6 and (best is None or abs(dd - t) < abs(best - t)):
                    best = dd
    rep.add(compare(f"shell {name} wall thickness", t, best))
    return {"summary": f"shell {name} {t:g} mm", "feature": name, "open_faces": len(opens)}


def draft(k, p: dict, rep: Report) -> dict:
    need(p, "faces", "angle", "pull")
    a = positive(p["angle"], "angle")
    if a >= 45:
        raise ModelError("the draft angle must be below 45 degrees")
    topo = k.topo()
    faces = refs.select_faces(topo, p["faces"], many=True)
    fixed = refs.select_faces(topo, p["fixed_plane"])
    if fixed.type != "plane":
        raise ModelError("fixed_plane must be a planar face")
    coll = k.app.TransientObjects.CreateFaceCollection()
    for f in faces:
        coll.Add(f.obj)
    feats = k.cd.Features.FaceDraftFeatures
    d = feats.CreateFaceDraftDefinition()
    d.SetFixedPlane(coll, fixed.obj, deg(a), 108289, deg(a), False)
    if p.get("reverse"):
        d.PullDirectionReversed = True if hasattr(d, "PullDirectionReversed") else None
    feat = feats.Add(d)
    name = finish(k, feat, p, rep)
    topo2 = k.topo()
    pull = geom.unit(fixed.normal)
    for f in faces:
        g = next((x for x in topo2.faces if x.feature and x.type == "plane" and x.normal and
                  geom.dist(x.origin, f.origin) < 1e6 and abs(geom.dot(geom.unit(x.normal), pull)) < 1 - 1e-9 and
                  geom.dist(x.box[0], f.box[0]) < 1e9 and x.id == f.id), None)
        if g is not None:
            got = abs(90 - geom.angle_between(g.normal, pull))
            rep.add(compare(f"draft {name} face {g.id} angle", a, got, 0.01, "deg"))
    return {"summary": f"draft {name} {a:g} deg", "feature": name}


def _parents(k, names):
    if not isinstance(names, (list, tuple)):
        names = [names]
    coll = k.app.TransientObjects.CreateObjectCollection()
    feats = []
    for n in names:
        f = k.feature(str(n))
        coll.Add(f)
        feats.append(f)
    return coll, feats


def _parent_delta(k, feats) -> float:
    """Volume the parents add or remove, measured by suppressing them."""
    full = volume(k)
    for f in feats:
        f.Suppressed = True
    without = volume(k)
    for f in feats:
        f.Suppressed = False
    return full - without


def pattern(k, p: dict, rep: Report) -> dict:
    need(p, "features", "kind")
    coll, feats = _parents(k, p["features"])
    delta = _parent_delta(k, feats)
    before = volume(k)
    kind = str(p["kind"]).lower()
    f = k.cd.Features
    if kind == "rectangular":
        need(p, "x_count", "x_spacing", "x_direction")
        xc = int(num(p["x_count"], "x_count"))
        if xc < 1:
            raise ModelError("x_count must be at least 1")
        xs = positive(p["x_spacing"], "x_spacing")
        from core.inventor import work

        xdir = work.axis_entity(k, p["x_direction"])
        yc = int(p.get("y_count", 1))
        args = [coll, xdir, True, xc, mm(xs), 33537]
        if yc > 1:
            ys = positive(p.get("y_spacing"), "y_spacing")
            ydir = work.axis_entity(k, p["y_direction"])
            feat = f.RectangularPatternFeatures.Add(coll, xdir, True, xc, mm(xs), 33537, None, ydir, True, yc,
                                                    mm(ys), 33537, None, 47363, 33793)
        else:
            feat = f.RectangularPatternFeatures.Add(coll, xdir, True, xc, mm(xs), 33537, None, None, True, 1,
                                                    mm(1), 33537, None, 47363, 33793)
        count = xc * max(yc, 1)
    elif kind == "circular":
        need(p, "axis", "count")
        from core.inventor import work

        n = int(num(p["count"], "count"))
        if n < 2:
            raise ModelError("circular pattern needs a count of at least 2")
        ang = num(p.get("angle", 360), "angle")
        feat = f.CircularPatternFeatures.Add(coll, work.axis_entity(k, p["axis"]), True, n, deg(ang), True, 47363)
        count = n
    elif kind == "mirror":
        need(p, "plane")
        from core.inventor import work

        feat = f.MirrorFeatures.Add(coll, work.plane(k, p["plane"]), False, 47363)
        count = 2
    else:
        raise ModelError("pattern kind: rectangular, circular or mirror")
    name = finish(k, feat, p, rep)
    after = volume(k)
    want = before + (count - 1) * delta
    rep.add(compare(f"pattern {name} volume ({count} instances)", want, after, max(0.01, 1e-5 * abs(want)), "mm3",
                    "parent feature volume change x instances"))
    return {"summary": f"{kind} pattern {name} x{count}", "feature": name, "instances": count}


def _threaded(face) -> bool:
    infos = face.obj.ThreadInfos
    return infos is not None and infos.Count > 0


def thread(k, p: dict, rep: Report) -> dict:
    need(p, "face", "thread")
    t = p["thread"]
    need(t, "size")
    topo = k.topo()
    face = refs.select_faces(topo, p["face"])
    if face.type != "cylinder":
        raise ModelError(f"face {face.id} is not cylindrical")
    if face.concave:
        raise ModelError("this is a hole wall; use the hole feature's thread for internal threads")
    size, pitch, desig = threads.designation(t["size"], t.get("pitch", "coarse"))
    cls = str(t.get("class") or "6g")
    threads.validate(k.app, False, desig, size, cls)
    d_mm = 2 * face.radius
    if d_mm < size - 0.02 or d_mm > size + 0.02:
        raise ModelError(f"cylinder is {d_mm:.4f} mm in diameter; thread {desig} needs {size} mm")
    ti = k.cd.Features.ThreadFeatures.CreateStandardThreadInfo(False, True, threads.THREAD_TYPE, desig, cls)
    edge = next((e for e in face.edges if e.type == "circle"), None)
    if edge is None:
        raise ModelError("the cylinder has no circular edge to start from")
    full = str(t.get("depth", "full")).lower() == "full"
    if full:
        feat = k.cd.Features.ThreadFeatures.Add(face.obj, edge.obj, ti, False, True)
    else:
        feat = k.cd.Features.ThreadFeatures.Add(face.obj, edge.obj, ti, False, False, mm(positive(t["depth"], "depth")))
    name = finish(k, feat, p, rep)
    td = measure.thread_data(feat)
    rep.add(flag(f"thread {name} designation", str(td.get("ThreadDesignation")) == desig, str(td.get("ThreadDesignation"))))
    rep.add(flag(f"thread {name} class", str(td.get("Class")) == cls, str(td.get("Class"))))
    rep.add(compare(f"thread {name} pitch", pitch, td.get("Pitch")))
    rep.add(compare(f"thread {name} cylinder diameter", float(size), d_mm))
    on = [f for f in k.topo().faces if f.type == "cylinder" and not f.concave and _threaded(f)]
    rep.add(flag(f"thread {name} lies on a cylinder of the part", any(abs(2 * f.radius - size) <= 0.01 for f in on)))
    if not full:
        rep.add(compare(f"thread {name} length", positive(t["depth"], "depth"), td.get("ThreadDepth")))
    return {"summary": f"thread {name} {desig}", "feature": name, "thread": td}


def suppress(k, p: dict, rep: Report) -> dict:
    need(p, "feature")
    f = k.feature(str(p["feature"]))
    on = not bool(p.get("restore"))
    before = volume(k)
    f.Suppressed = on
    rep.add(flag(f"feature {f.Name} suppressed={on}", bool(f.Suppressed) == on))
    return {"summary": f"{'suppressed' if on else 'restored'} {f.Name}", "volume_change_mm3": volume(k) - before}


def delete(k, p: dict, rep: Report) -> dict:
    need(p, "feature")
    name = str(p["feature"])
    k.feature(name).Delete()
    rep.add(flag(f"feature {name} deleted", name not in k.feature_names()))
    return {"summary": f"deleted {name}"}


def rename(k, p: dict, rep: Report) -> dict:
    need(p, "feature", "name")
    f = k.feature(str(p["feature"]))
    new = str(p["name"])
    if new in k.feature_names():
        raise ModelError(f"a feature named '{new}' already exists")
    f.Name = new
    rep.add(flag(f"feature renamed to {new}", f.Name == new))
    return {"summary": f"renamed to {new}"}


def edit(k, p: dict, rep: Report) -> dict:
    """Change a named model parameter of a feature (for example d0 of an extrusion), then verify health."""
    need(p, "feature", "parameter", "value")
    f = k.feature(str(p["feature"]))
    par = None
    for i in range(1, f.Parameters.Count + 1):
        if f.Parameters.Item(i).Name == str(p["parameter"]):
            par = f.Parameters.Item(i)
    if par is None:
        names = [f.Parameters.Item(i).Name for i in range(1, f.Parameters.Count + 1)]
        raise ModelError(f"feature {f.Name} has no parameter '{p['parameter']}'; parameters: {', '.join(names)}")
    unit = str(par.Units)
    value = positive(p["value"], "value") if p.get("positive", True) else num(p["value"], "value")
    par.Expression = f"{value:.10g} {'deg' if 'deg' in unit.lower() else 'mm'}"
    k.doc.Update()
    h = measure.feature_health(f)
    rep.add(flag(f"feature {f.Name} health after edit", h["ok"], h["status"]))
    shown = par.Value
    got = math.degrees(shown) if "deg" in unit.lower() else shown * 10.0
    rep.add(compare(f"{f.Name}.{par.Name}", value, got, 0.01, "deg" if "deg" in unit.lower() else "mm"))
    return {"summary": f"{f.Name}.{par.Name} = {value:g}", "volume_mm3": volume(k)}


FEATURES: dict[str, Callable] = {"chamfer": chamfer, "shell": shell, "draft": draft, "pattern": pattern,
                                 "thread": thread, "suppress": suppress, "delete": delete, "rename": rename,
                                 "edit": edit}

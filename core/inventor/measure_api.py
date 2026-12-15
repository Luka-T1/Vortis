"""The 'measure' action: read dimensions back from the model, nothing is changed."""
from __future__ import annotations

from core.inventor import geom, measure, refs
from core.inventor.ops import ModelError


def _r(v, n=6):
    if isinstance(v, (list, tuple)):
        return [_r(x, n) for x in v]
    if isinstance(v, float):
        return round(v, n)
    return v


def run(k, p: dict) -> dict:
    what = str(p.get("what") or "overall").lower()
    out: dict = {"what": what}
    if what in ("overall", "bbox", "size"):
        b = measure.body_box(k.cd)
        out.update(size_mm=_r(b["size"]), min_mm=_r(b["min"]), max_mm=_r(b["max"]))
    elif what in ("mass", "volume", "cog"):
        out.update({key: _r(v) for key, v in measure.volume_mass(k.cd).items()})
    elif what == "holes":
        topo = k.topo()
        out["holes"] = [{key: _r(v) for key, v in measure.hole_data(f).items()} for f in measure.hole_faces(topo)]
    elif what == "distance":
        topo = k.topo()
        a, b = p.get("a"), p.get("b")
        if a is None or b is None:
            raise ModelError("distance needs a and b selectors (faces or edges)")
        ea, eb = _entity(k, topo, a), _entity(k, topo, b)
        out["distance_mm"] = _r(k.app.MeasureTools.GetMinimumDistance(ea.obj, eb.obj, 0, 0) * 10.0)
        out["a"], out["b"] = ea.id, eb.id
        if isinstance(ea, refs.Face) and isinstance(eb, refs.Face) and ea.type == eb.type == "plane":
            try:
                out["plane_distance_mm"] = _r(measure.plane_distance(ea, eb))
            except ModelError:
                pass
    elif what == "wall":
        topo = k.topo()
        a, b = refs.select_faces(topo, p["a"]), refs.select_faces(topo, p["b"])
        out["thickness_mm"] = _r(measure.plane_distance(a, b))
    elif what == "angle":
        topo = k.topo()
        ea, eb = _entity(k, topo, p["a"]), _entity(k, topo, p["b"])
        out["angle_deg"] = _r(measure.angle_between(k.app, ea.obj, eb.obj))
    elif what == "fillets":
        out["radii_mm"] = _r(measure.fillet_radii(k.topo(), str(p.get("feature") or "")))
    elif what == "thread":
        out["thread"] = measure.thread_data(k.feature(str(p.get("feature") or "")))
    elif what == "health":
        out["features"] = measure.all_features_health(k.cd)
    elif what == "features":
        out["features"] = k.feature_names()
    elif what == "sketch":
        out.update(k.session(p.get("sketch")).status())
    else:
        raise ModelError("measure what: overall, mass, holes, distance, wall, angle, fillets, thread, health, features, sketch")
    out["summary"] = f"measured {what}"
    return out


def _entity(k, topo, spec):
    if isinstance(spec, dict) and ("edge" in spec):
        return refs.select_edges(topo, spec["edge"], many=False)
    if isinstance(spec, str) and spec[:1] == "e" and spec[1:].isdigit():
        return topo.edge(spec)
    return refs.select_faces(topo, spec)

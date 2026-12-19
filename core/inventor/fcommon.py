"""Helpers shared by the feature builders."""
from __future__ import annotations

from typing import Any

from core.inventor import geom, measure, refs
from core.inventor.checks import Report, flag
from core.inventor.enums import NEGATIVE, OPERATIONS, POSITIVE, SYMMETRIC
from core.inventor.ops import ModelError, has_body

DIRECTIONS = {"positive": POSITIVE, "negative": NEGATIVE, "symmetric": SYMMETRIC}


def num(v: Any, what: str) -> float:
    if isinstance(v, bool) or v in (None, ""):
        raise ModelError(f"missing {what}; give the number, no default is assumed")
    try:
        return float(str(v).replace(",", "."))
    except ValueError as e:
        raise ModelError(f"{what} '{v}' is not a number") from e


def positive(v: Any, what: str) -> float:
    x = num(v, what)
    if x <= 0:
        raise ModelError(f"{what} must be greater than zero")
    return x


def mm(v: float) -> str:
    return f"{v:.10g} mm"


def deg(v: float) -> str:
    return f"{v:.10g} deg"


def operation(k, p: dict) -> tuple[str, int]:
    body = has_body(k.cd)
    name = str(p.get("operation") or ("join" if body else "new_body")).lower()
    if name not in OPERATIONS:
        raise ModelError(f"operation '{name}' does not exist; use join, cut, intersect, new_body")
    if not body and name in ("cut", "intersect"):
        raise ModelError("there is no body to cut or intersect yet")
    if not body:
        name = "new_body"
    return name, OPERATIONS[name]


def finish(k, feat, p: dict, rep: Report) -> str:
    """Rename if asked, then require a healthy feature."""
    if p.get("name"):
        name = str(p["name"])
        if name in k.feature_names() and feat.Name != name:
            raise ModelError(f"a feature named '{name}' already exists")
        feat.Name = name
    h = measure.feature_health(feat)
    rep.add(flag(f"feature {feat.Name} health", h["ok"], h["status"]))
    return feat.Name


def volume(k) -> float:
    try:
        return measure.volume_mass(k.cd)["volume_mm3"]
    except ModelError:
        return 0.0


def plane_of_sketch(sess) -> tuple:
    g = sess.sk.PlanarEntityGeometry
    n = geom.vec(g.Normal)
    o = geom.tup(g.RootPoint)
    return o, n


def side_offsets(k, feature: str, n, origin) -> list[float]:
    """Distances along n of the corners of a feature's walls, for an end face that merged into its neighbour."""
    out = []
    for f in k.topo().faces:
        if f.feature == feature and not (f.type == "plane" and f.normal is not None and geom.parallel(f.normal, n, 0.05)):
            out += [geom.dot(geom.sub(geom.tup(v.Point, 10.0), origin), geom.unit(n)) for v in f.obj.Vertices]
    return out


def cap_faces(k, feature: str, n) -> list:
    topo = k.topo()
    return [f for f in topo.faces if f.feature == feature and f.type == "plane" and f.normal is not None
            and geom.parallel(f.normal, n, 0.05)]



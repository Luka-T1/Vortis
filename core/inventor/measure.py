"""Read real dimensions back from Inventor geometry at full precision.

Everything here is measured from the B-rep (faces, edges, range boxes),
MeasureTools, mass properties and feature objects, never from what was
requested. Results are in millimetres, degrees, grams and cubic millimetres.
"""
from __future__ import annotations

import math
from typing import Any, Optional

from core.inventor import geom
from core.inventor.enums import HEALTH_NAMES, HEALTHY
from core.inventor.ops import ModelError, has_body
from core.inventor.refs import Edge, Face, Topology


def solids(cd) -> list:
    out = []
    for i in range(1, cd.SurfaceBodies.Count + 1):
        b = cd.SurfaceBodies.Item(i)
        if b.IsSolid:
            out.append(b)
    return out


def body_box(cd) -> dict:
    """Tight bounding box of all solid bodies."""
    bodies = solids(cd)
    if not bodies:
        raise ModelError("the part has no solid body")
    lo = [math.inf] * 3
    hi = [-math.inf] * 3
    for b in bodies:
        try:
            r = b.PreciseRangeBox
        except Exception:
            r = b.RangeBox
        a, c = geom.tup(r.MinPoint), geom.tup(r.MaxPoint)
        for i in range(3):
            lo[i], hi[i] = min(lo[i], a[i]), max(hi[i], c[i])
    return {"min": tuple(lo), "max": tuple(hi), "size": tuple(hi[i] - lo[i] for i in range(3))}


def volume_mass(cd) -> dict:
    """Volume (mm3), mass (g) and centre of mass (mm) from Inventor's own mass properties."""
    if not has_body(cd):
        raise ModelError("the part has no body")
    mp = cd.MassProperties
    out = {"volume_mm3": mp.Volume * 1000.0, "mass_g": mp.Mass * 1000.0,
           "cog_mm": geom.tup(mp.CenterOfMass)}
    try:
        out["surface_area_mm2"] = mp.Area * 100.0
    except Exception:
        pass
    return out


def hole_faces(topo: Topology) -> list[Face]:
    return [f for f in topo.faces if f.type == "cylinder" and f.concave]


def hole_data(f: Face) -> dict:
    """Diameter, axis position and depth of one cylindrical hole face."""
    u = geom.unit(f.axis)
    centres = [e.center for e in f.edges if e.radius is not None]
    heights = [geom.dot(c, u) for c in centres]
    depth = (max(heights) - min(heights)) if len(heights) >= 2 else None
    base = f.origin
    p = geom.sub(base, geom.mul(u, geom.dot(base, u)))
    return {"face": f.id, "diameter_mm": 2 * f.radius, "axis_dir": u, "axis_point_mm": p,
            "depth_mm": depth, "feature": f.feature, "through": _through(f, depth)}


def _through(f: Face, depth: Optional[float]) -> Optional[bool]:
    return None if depth is None else all(e.faces and len(e.faces) == 2 for e in f.edges if e.radius is not None)


def plane_distance(a: Face, b: Face) -> float:
    """Distance between two parallel planar faces, e.g. a wall thickness."""
    if a.normal is None or b.normal is None:
        raise ModelError("both faces must be planar")
    if not geom.parallel(a.normal, b.normal, 0.05):
        raise ModelError(f"faces {a.id} and {b.id} are not parallel")
    return abs(geom.dot(geom.sub(b.origin, a.origin), geom.unit(a.normal)))


def axis_to_plane(hole: dict, plane: Face) -> float:
    """Distance of a hole axis from a planar face the axis runs parallel to."""
    if plane.normal is None:
        raise ModelError("the reference must be a planar face")
    return abs(geom.dot(geom.sub(hole["axis_point_mm"], plane.origin), geom.unit(plane.normal)))


def axis_to_axis(a: dict, b: dict) -> float:
    return geom.point_line_distance(b["axis_point_mm"], a["axis_point_mm"], a["axis_dir"])


def minimum_distance(app, a, b) -> float:
    """MeasureTools minimum distance between two B-rep entities in mm."""
    return app.MeasureTools.GetMinimumDistance(a, b, 0, 0) * 10.0


def angle_between(app, a, b) -> float:
    return math.degrees(app.MeasureTools.GetAngle(a, b))


def fillet_radii(topo: Topology, feature: str) -> list[float]:
    """Radii of the faces a fillet feature created, read from the face geometry."""
    out = []
    for f in topo.faces:
        if f.feature != feature:
            continue
        if f.type == "cylinder":
            out.append(f.radius)
        elif f.type == "torus":
            out.append(f.minor)
    return sorted(set(round(r, 9) for r in out))


def chamfer_sizes(topo: Topology, feature: str) -> list[dict]:
    """For each planar face created by a chamfer: its width across the bevel and the angle to neighbours."""
    out = []
    for f in topo.faces:
        if f.feature != feature or f.type != "plane":
            continue
        out.append({"face": f.id, "width_mm": _face_width(f), "normal": f.normal})
    return out


def _face_width(f: Face) -> float:
    lines = sorted((e.length for e in f.edges), key=lambda v: v)
    return lines[0] if lines else 0.0


def feature_health(feature) -> dict:
    code = None
    try:
        code = int(feature.HealthStatus)
    except Exception:
        pass
    name = HEALTH_NAMES.get(code, f"code {code}")
    try:
        suppressed = bool(feature.Suppressed)
    except Exception:
        suppressed = False
    return {"feature": getattr(feature, "Name", "?"), "status": name, "ok": code in HEALTHY and not suppressed,
            "suppressed": suppressed}


def all_features_health(cd) -> list[dict]:
    out = []
    feats = cd.Features
    for i in range(1, feats.Count + 1):
        out.append(feature_health(feats.Item(i)))
    return out


def sketch_status(sk) -> dict:
    """Constraint state of a sketch and the entities that are still free."""
    names = {51713: "fully_constrained", 51714: "under_constrained", 51715: "over_constrained",
             51716: "unknown"}
    free = []
    for coll in (sk.SketchLines, sk.SketchArcs, sk.SketchCircles, sk.SketchPoints):
        for i in range(1, coll.Count + 1):
            e = coll.Item(i)
            try:
                if int(e.ConstraintStatus) != 51713:
                    free.append(e)
            except Exception:
                pass
    try:
        code = int(sk.ConstraintStatus)
    except Exception:
        code = 51716
    return {"status": names.get(code, "unknown"), "fully_constrained": code == 51713,
            "geometric_constraints": sk.GeometricConstraints.Count,
            "dimensions": sk.DimensionConstraints.Count, "free_entities": len(free)}


def thread_data(hole_feature) -> dict:
    """Thread designation, class and depth of a tapped hole as stored in the feature."""
    out: dict[str, Any] = {"tapped": bool(hole_feature.Tapped)}
    if not out["tapped"]:
        return out
    ti = hole_feature.TapInfo
    for key in ("ThreadDesignation", "Class", "ThreadType", "RightHanded", "FullTapDepth", "ThreadDepth",
                "NominalDiameter", "Pitch", "TapDrillDiameter", "MajorDiameter", "MinorDiameter",
                "ThreadDepthIsFull", "Direction", "ThreadDescription"):
        try:
            v = getattr(ti, key)
        except Exception:
            continue
        if isinstance(v, float):
            v = v * 10.0 if key in ("ThreadDepth", "NominalDiameter", "Pitch", "TapDrillDiameter",
                                     "MajorDiameter", "MinorDiameter") else v
        out[key] = v
    return out

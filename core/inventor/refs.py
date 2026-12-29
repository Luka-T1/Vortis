"""Faces and edges chosen by rule instead of by mouse.

A selector is a dict of criteria. Every criterion narrows the candidates;
when more than one candidate is left for a single-target request the call
fails with the list of candidates, it never picks silently. Lengths are
millimetres, vectors are in model space.
"""
from __future__ import annotations

import math
from typing import Any, Optional

from core.inventor import geom
from core.inventor.enums import (CURVE_ARC, CURVE_CIRCLE, CURVE_LINE, CURVE_NAMES, SURFACE_NAMES,
                                 SURF_CONE, SURF_CYLINDER, SURF_PLANE, SURF_SPHERE, SURF_TORUS)
from core.inventor.ops import ModelError

NORMAL_TOL_DEG = 1.0
SIZE_TOL = 1e-3
TIE_TOL = 1e-4


class Ambiguous(ModelError):
    def __init__(self, message: str, candidates: list):
        super().__init__(message)
        self.candidates = candidates


def _num(v: Any, what: str) -> float:
    try:
        return float(str(v).replace(",", "."))
    except ValueError as e:
        raise ModelError(f"{what} '{v}' is not a number") from e


def _vec3(v: Any, what: str):
    try:
        x, y, z = (float(c) for c in v)
    except (TypeError, ValueError) as e:
        raise ModelError(f"{what} needs three numbers [x, y, z] in mm") from e
    return (x, y, z)


def _mm(c):
    return (c[0] * 10.0, c[1] * 10.0, c[2] * 10.0)


class _later:
    """An attribute read from Inventor on first use and then kept."""

    def __init__(self, fn):
        self.fn = fn

    def __set_name__(self, owner, name):
        self.name = name

    def __get__(self, obj, owner=None):
        if obj is None:
            return self
        v = obj.__dict__[self.name] = self.fn(obj)
        return v


class Face:
    def __init__(self, obj, idx: int, body: int, tg=None):
        self.obj, self.idx, self.body, self.tg = obj, idx, body, tg
        self.id = f"f{idx}"
        st = obj.SurfaceType
        self.surface = st
        self.type = SURFACE_NAMES.get(st, "other")
        g = obj.Geometry
        self.normal = self.axis = self.origin = None
        self.radius = self.minor = self.half_angle = None
        if st == SURF_PLANE:
            root, n = g.GetPlaneData()
            self.normal = geom.mul(n, -1.0) if obj.IsParamReversed else tuple(n)
            self.origin = _mm(root)
        elif st == SURF_CYLINDER:
            base, self.axis, r = g.GetCylinderData()
            self.origin, self.radius = _mm(base), r * 10.0
        elif st == SURF_CONE:
            base, self.axis, r, half, _ = g.GetConeData()
            self.origin, self.radius, self.half_angle = _mm(base), r * 10.0, math.degrees(half)
        elif st == SURF_TORUS:
            c, self.axis, major, minor = g.GetTorusData()
            self.origin, self.radius, self.minor = _mm(c), major * 10.0, minor * 10.0
        elif st == SURF_SPHERE:
            c, r = g.GetSphereData()
            self.origin, self.radius = _mm(c), r * 10.0
        self.edges: list[Edge] = []

    @_later
    def concave(self) -> bool:
        """True for a hole wall: the outward normal points at the axis, not away from it."""
        if self.radius is None:
            return False
        at = self.obj.PointOnFace.GetPointData()
        normal = self.obj.Evaluator.GetNormalAtPoint(at, (0.0, 0.0, 0.0))[1]
        v = geom.sub(_mm(at), self.origin)
        if self.axis is not None:
            v = geom.sub(v, geom.mul(self.axis, geom.dot(v, self.axis)))
        if self.surface == SURF_TORUS:
            v = geom.sub(_mm(at), geom.add(self.origin, geom.mul(geom.unit(v), self.radius)))
        return geom.dot(normal, v) < 0

    @_later
    def box(self):
        lo, hi = self.obj.Evaluator.RangeBox.GetBoxData()
        return _mm(lo), _mm(hi)

    @_later
    def area(self) -> float:
        return self.obj.Evaluator.Area * 100.0

    @_later
    def feature(self) -> str:
        try:
            return self.obj.CreatedByFeature.Name
        except Exception:
            return ""

    @property
    def diameter(self) -> Optional[float]:
        return None if self.radius is None else 2 * self.radius

    def point(self):
        return geom.tup(self.obj.PointOnFace)

    def describe(self) -> str:
        bits = [self.id, self.type]
        if self.normal:
            bits.append("normal " + ",".join(f"{c:.3g}" for c in self.normal))
        if self.radius is not None:
            bits.append(f"{'hole' if self.concave else 'boss'} d={2 * self.radius:.4g}")
        c = [(self.box[0][i] + self.box[1][i]) / 2 for i in range(3)]
        bits.append("centre " + ",".join(f"{v:.4g}" for v in c))
        bits.append(f"area {self.area:.4g}")
        if self.feature:
            bits.append(self.feature)
        return " ".join(bits)

    def summary(self) -> dict:
        return {"id": self.id, "type": self.type, "normal": self.normal, "diameter": self.diameter,
                "kind": ("hole" if self.concave else "boss") if self.radius is not None else None,
                "area_mm2": round(self.area, 4), "feature": self.feature,
                "box_mm": [list(map(lambda v: round(v, 4), p)) for p in self.box]}


class Edge:
    def __init__(self, obj, idx: int, convexity=None):
        self.obj, self.idx = obj, idx
        self.id = f"e{idx}"
        self.curve = obj.GeometryType
        self.type = CURVE_NAMES.get(self.curve, "other")
        self._convexity = convexity
        self.faces: list[Face] = []
        self.radius = self.center = self.axis = self.direction = None
        start, end = obj.Evaluator.GetEndPoints()
        self.start, self.end = _mm(start), _mm(end)
        self.length = geom.dist(self.start, self.end)
        if self.curve == CURVE_LINE:
            self.direction = geom.unit(geom.sub(self.end, self.start))
        elif self.curve == CURVE_CIRCLE:
            c, self.axis, r = obj.Geometry.GetCircleData()
            self.center, self.radius = _mm(c), r * 10.0
            self.length = 2 * math.pi * self.radius
        elif self.curve == CURVE_ARC:
            c, self.axis, _, r, _, sweep = obj.Geometry.GetArcData()
            self.center, self.radius = _mm(c), r * 10.0
            self.length = abs(sweep) * self.radius

    @_later
    def convex(self) -> Optional[bool]:
        return None if self._convexity is None else self._convexity().get(self.obj.TransientKey)

    @_later
    def mid(self):
        if self.curve == CURVE_LINE:
            return geom.mul(geom.add(self.start, self.end), 0.5)
        return _mm(self.obj.PointOnEdge.GetPointData())

    @property
    def feature(self) -> str:
        return self.faces[0].feature if self.faces else ""

    def describe(self) -> str:
        bits = [self.id, self.type, f"length {self.length:.4g}",
                "from " + ",".join(f"{v:.4g}" for v in self.start),
                "to " + ",".join(f"{v:.4g}" for v in self.end)]
        if self.radius is not None:
            bits.append(f"r={self.radius:.4g}")
        if self.convex is not None:
            bits.append("convex" if self.convex else "concave")
        return " ".join(bits)

    def summary(self) -> dict:
        return {"id": self.id, "type": self.type, "length_mm": round(self.length, 4),
                "start_mm": [round(v, 4) for v in self.start], "end_mm": [round(v, 4) for v in self.end],
                "radius_mm": None if self.radius is None else round(self.radius, 4),
                "convex": self.convex, "faces": [f.id for f in self.faces]}


class _Convexity:
    """Convex and concave edge keys of one body, read only when a selector asks for them."""

    def __init__(self, body):
        self.body, self.keys = body, None

    def __call__(self) -> dict:
        if self.keys is None:
            self.keys = {e.TransientKey: True for e in _items(self.body.ConvexEdges)}
            self.keys.update({e.TransientKey: False for e in _items(self.body.ConcaveEdges)})
        return self.keys


class Topology:
    """Snapshot of the faces and edges of the solid bodies, valid until the model changes."""

    def __init__(self, cd, tg=None):
        self.faces: list[Face] = []
        self.edges: list[Edge] = []
        for b in range(1, cd.SurfaceBodies.Count + 1):
            body = cd.SurfaceBodies.Item(b)
            if not body.IsSolid:
                continue
            convexity = _Convexity(body)
            seen: dict = {}
            for f in _items(body.Faces):
                face = Face(f, len(self.faces) + 1, b, tg)
                self.faces.append(face)
                for e in _items(f.Edges):
                    if e.Evaluator is None:     # the tip of a cone is an edge without a curve
                        continue
                    key = e.TransientKey
                    edge = seen.get(key)
                    if edge is None:
                        edge = seen[key] = Edge(e, len(self.edges) + 1, convexity)
                        self.edges.append(edge)
                    if face not in edge.faces:
                        edge.faces.append(face)
                        face.edges.append(edge)

    def face(self, ident: str) -> Face:
        for f in self.faces:
            if f.id == ident:
                return f
        raise ModelError(f"face {ident} does not exist; list the faces again")

    def edge(self, ident: str) -> Edge:
        for e in self.edges:
            if e.id == ident:
                return e
        raise ModelError(f"edge {ident} does not exist; list the edges again")

    def listing(self) -> dict:
        return {"faces": [f.summary() for f in self.faces], "edges": [e.summary() for e in self.edges]}


def _items(coll):
    return [coll.Item(i) for i in range(1, coll.Count + 1)]


def _extreme(cands, key, label: str, tol: float = TIE_TOL):
    """Candidates sharing the best value of key; used to resolve 'top', 'largest' and friends."""
    best = max(key(c) for c in cands)
    return [c for c in cands if key(c) >= best - tol]


def _side_normal(name: str):
    n = str(name).lower()
    if n not in geom.SIDES:
        raise ModelError(f"side '{name}' is unknown; use top, bottom, left, right, front, back")
    return geom.SIDES[n]


def _filter_faces(topo: Topology, spec: dict) -> list[Face]:
    c = list(topo.faces)
    used = set()
    if "id" in spec:
        c = [f for f in c if f.id == str(spec["id"])]
        used.add("id")
        if not c:
            raise ModelError(f"face {spec['id']} does not exist; list the faces again")
    if "type" in spec:
        t = str(spec["type"]).lower()
        c = [f for f in c if f.type == t]
        used.add("type")
    if "feature" in spec:
        c = [f for f in c if f.feature == str(spec["feature"])]
        used.add("feature")
    if "kind" in spec:
        want_hole = str(spec["kind"]).lower() in ("hole", "concave", "inner")
        c = [f for f in c if f.radius is not None and f.concave == want_hole]
        used.add("kind")
    if "convex" in spec:
        c = [f for f in c if f.radius is not None and f.concave != bool(spec["convex"])]
        used.add("convex")
    if "concave" in spec:
        c = [f for f in c if f.radius is not None and f.concave == bool(spec["concave"])]
        used.add("concave")
    tol = _num(spec.get("tol", SIZE_TOL), "tol")
    if "radius" in spec:
        r = _num(spec["radius"], "radius")
        c = [f for f in c if f.radius is not None and abs(f.radius - r) <= tol]
        used.add("radius")
    if "diameter" in spec:
        d = _num(spec["diameter"], "diameter")
        c = [f for f in c if f.radius is not None and abs(2 * f.radius - d) <= tol]
        used.add("diameter")
    if "normal" in spec:
        n = _vec3(spec["normal"], "normal")
        c = [f for f in c if f.normal is not None and geom.along(f.normal, n, NORMAL_TOL_DEG)]
        used.add("normal")
    if "side" in spec:
        n = _side_normal(spec["side"])
        c = [f for f in c if f.normal is not None and geom.along(f.normal, n, NORMAL_TOL_DEG)]
        if len(c) > 1:
            c = _extreme(c, lambda f: geom.dot(f.origin, n), "side", SIZE_TOL)
        used.add("side")
    if "parallel_to" in spec:
        n = _vec3(spec["parallel_to"], "parallel_to")
        c = [f for f in c if f.normal is not None and geom.parallel(f.normal, n, NORMAL_TOL_DEG)]
        used.add("parallel_to")
    if "axis" in spec:
        a = geom.AXES.get(str(spec["axis"]).lower()) or _vec3(spec["axis"], "axis")
        c = [f for f in c if f.axis is not None and geom.parallel(f.axis, a, NORMAL_TOL_DEG)]
        used.add("axis")
    if "min_area" in spec:
        c = [f for f in c if f.area >= _num(spec["min_area"], "min_area")]
        used.add("min_area")
    if "area" in spec:
        a = _num(spec["area"], "area")
        c = [f for f in c if abs(f.area - a) <= max(tol, 1e-3 * a)]
        used.add("area")
    if "adjacent_to" in spec:
        other = select_faces(topo, spec["adjacent_to"], many=False)
        c = [f for f in c if f is not other and any(e in other.edges for e in f.edges)]
        used.add("adjacent_to")
    if "contains_point" in spec:
        p = _vec3(spec["contains_point"], "contains_point")
        c = [f for f in c if _near_face(f, p) <= SIZE_TOL]
        used.add("contains_point")
    if "at" in spec:
        p = _vec3(spec["at"], "at")
        if not c:
            used.add("at")
        else:
            ds = [(_near_face(f, p), f) for f in c]
            best = min(d for d, _ in ds)
            c = [f for d, f in ds if d <= best + TIE_TOL]
            used.add("at")
    if "largest" in spec and spec["largest"] and c:
        c = _extreme(c, lambda f: f.area, "largest", 1e-6)
        used.add("largest")
    if "smallest" in spec and spec["smallest"] and c:
        low = min(f.area for f in c)
        c = [f for f in c if f.area <= low + 1e-6]
        used.add("smallest")
    extra = set(spec) - used - {"tol", "many"}
    if extra:
        raise ModelError(f"unknown face criteria: {', '.join(sorted(extra))}")
    return c


def _near_face(f: Face, p) -> float:
    if f.tg is not None:
        try:
            q = f.obj.GetClosestPointTo(f.tg.CreatePoint(p[0] / 10, p[1] / 10, p[2] / 10))
            return geom.dist(geom.tup(q), p)
        except Exception:
            pass
    lo, hi = f.box
    return geom.norm(tuple(max(lo[i] - p[i], 0.0, p[i] - hi[i]) for i in range(3)))


def select_faces(topo: Topology, spec: Any, many: bool = False):
    spec = _as_spec(spec)
    cands = _filter_faces(topo, spec)
    many = many or bool(spec.get("many"))
    if not cands:
        raise ModelError(f"no face matches {spec}; faces are: " + "; ".join(f.describe() for f in topo.faces[:12]))
    if many:
        return cands
    if len(cands) > 1:
        raise Ambiguous(f"{len(cands)} faces match {spec}, say which: " + "; ".join(f.describe() for f in cands[:12]),
                        [f.id for f in cands])
    return cands[0]


def _as_spec(spec: Any) -> dict:
    if isinstance(spec, dict):
        return dict(spec)
    if isinstance(spec, str):
        t = spec.strip().lower()
        if t in geom.SIDES:
            return {"side": t}
        if t[:1] in "fe" and t[1:].isdigit():
            return {"id": t}
    raise ModelError(f"selector {spec!r} is not understood; give a dict such as {{'side': 'top'}}")


def _filter_edges(topo: Topology, spec: dict) -> list[Edge]:
    c = list(topo.edges)
    used = set()
    tol = _num(spec.get("tol", SIZE_TOL), "tol")
    if "id" in spec:
        ids = spec["id"] if isinstance(spec["id"], (list, tuple)) else [spec["id"]]
        c = [e for e in c if e.id in {str(i) for i in ids}]
        used.add("id")
    if "type" in spec:
        c = [e for e in c if e.type == str(spec["type"]).lower()]
        used.add("type")
    if "of_face" in spec:
        faces = select_faces(topo, spec["of_face"], many=bool(spec.get("many")))
        faces = faces if isinstance(faces, list) else [faces]
        c = [e for e in c if any(f in e.faces for f in faces)]
        used.add("of_face")
    if "between" in spec:
        pair = spec["between"]
        if not isinstance(pair, (list, tuple)) or len(pair) != 2:
            raise ModelError("between needs two face selectors")
        a = select_faces(topo, pair[0])
        b = select_faces(topo, pair[1])
        c = [e for e in c if a in e.faces and b in e.faces]
        used.add("between")
    if "feature" in spec:
        c = [e for e in c if any(f.feature == str(spec["feature"]) for f in e.faces)]
        used.add("feature")
    if "convex" in spec:
        c = [e for e in c if e.convex is bool(spec["convex"])]
        used.add("convex")
    if "concave" in spec:
        c = [e for e in c if e.convex is (not bool(spec["concave"]))]
        used.add("concave")
    if "direction" in spec:
        d = geom.AXES.get(str(spec["direction"]).lower()) if isinstance(spec["direction"], str) \
            else _vec3(spec["direction"], "direction")
        if d is None:
            raise ModelError("direction must be x, y, z or a vector")
        c = [e for e in c if e.direction is not None and geom.parallel(e.direction, d, NORMAL_TOL_DEG)]
        used.add("direction")
    if "radius" in spec:
        r = _num(spec["radius"], "radius")
        c = [e for e in c if e.radius is not None and abs(e.radius - r) <= tol]
        used.add("radius")
    if "diameter" in spec:
        r = _num(spec["diameter"], "diameter") / 2
        c = [e for e in c if e.radius is not None and abs(e.radius - r) <= tol]
        used.add("diameter")
    if "length" in spec:
        ln = _num(spec["length"], "length")
        c = [e for e in c if abs(e.length - ln) <= max(tol, 1e-4 * ln)]
        used.add("length")
    if "side" in spec:
        n = _side_normal(spec["side"])
        far = max((geom.dot(e.mid, n) for e in topo.edges), default=0.0)
        c = [e for e in c if abs(geom.dot(e.start, n) - far) <= SIZE_TOL and abs(geom.dot(e.end, n) - far) <= SIZE_TOL]
        used.add("side")
    if "at" in spec:
        p = _vec3(spec["at"], "at")
        if c:
            ds = [(geom.dist(e.mid, p) if e.type != "line" else _seg_dist(p, e.start, e.end), e) for e in c]
            best = min(d for d, _ in ds)
            c = [e for d, e in ds if d <= best + TIE_TOL]
        used.add("at")
    if spec.get("longest") and c:
        top = max(e.length for e in c)
        c = [e for e in c if e.length >= top - TIE_TOL]
        used.add("longest")
    if spec.get("shortest") and c:
        low = min(e.length for e in c)
        c = [e for e in c if e.length <= low + TIE_TOL]
        used.add("shortest")
    if spec.get("all"):
        used.add("all")
    extra = set(spec) - used - {"tol", "many"}
    if extra:
        raise ModelError(f"unknown edge criteria: {', '.join(sorted(extra))}")
    return c


def _seg_dist(p, a, b) -> float:
    ab = geom.sub(b, a)
    t = max(0.0, min(1.0, geom.dot(geom.sub(p, a), ab) / max(geom.dot(ab, ab), 1e-12)))
    return geom.dist(p, geom.add(a, geom.mul(ab, t)))


def select_edges(topo: Topology, spec: Any, many: bool = True):
    """Edges for fillet/chamfer (many) or a single edge; a list of selectors unions their results."""
    if isinstance(spec, (list, tuple)):
        out: list[Edge] = []
        for s in spec:
            for e in select_edges(topo, s, many=many):
                if e not in out:
                    out.append(e)
        return out
    if isinstance(spec, str):
        t = spec.strip().lower()
        if t[:1] == "e" and t[1:].isdigit():
            spec = {"id": t}
        else:
            raise ModelError(f"edge selector {spec!r} is not understood")
    spec = dict(spec)
    cands = _filter_edges(topo, spec)
    if not cands:
        raise ModelError(f"no edge matches {spec}")
    if many or spec.get("many"):
        return cands
    if len(cands) > 1:
        raise Ambiguous(f"{len(cands)} edges match {spec}, say which: " + "; ".join(e.describe() for e in cands[:12]),
                        [e.id for e in cands])
    return cands[0]

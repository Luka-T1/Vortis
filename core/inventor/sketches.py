"""Sketch session: geometry, constraints and dimensions by explicit numbers.

Every entity gets a stable id (l1, a2, c3, p4, ...) that later commands use to
refer to it. Points are given in millimetres, in the sketch plane (x, y) or,
with coords="model", as model-space (x, y, z) that is converted to the plane.
"""
from __future__ import annotations

import math
from typing import Any, Optional

from core.inventor import geom, measure
from core.inventor.enums import DIM_ALIGNED, DIM_HORIZONTAL, DIM_VERTICAL
from core.inventor.ops import ModelError

PREFIX = {"line": "l", "arc": "a", "circle": "c", "point": "p", "spline": "s", "ellipse": "e"}
ORIENT = {"aligned": DIM_ALIGNED, "horizontal": DIM_HORIZONTAL, "vertical": DIM_VERTICAL}
CONSTRAINTS = ("coincident", "horizontal", "vertical", "parallel", "perpendicular", "tangent", "concentric",
               "equal", "symmetric", "midpoint", "collinear", "ground")


def _f(v: Any, what: str) -> float:
    if isinstance(v, bool):
        raise ModelError(f"{what} must be a number")
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError) as e:
        raise ModelError(f"{what} '{v}' is not a number") from e


def need(p: dict, *keys: str) -> None:
    missing = [k for k in keys if p.get(k) in (None, "")]
    if missing:
        raise ModelError("missing " + ", ".join(missing) + "; give the number, no default is assumed")


class SketchSession:
    def __init__(self, app, cd, sk, name: str, coords: str = "sketch", plane: str = ""):
        self.app, self.cd, self.sk, self.name, self.plane = app, cd, sk, name, plane
        self.coords = coords
        self.tg = app.TransientGeometry
        self.ents: dict[str, Any] = {}
        self.kinds: dict[str, str] = {}
        self.dims: dict[str, Any] = {}
        self.n = 0
        self.nd = 0
        self._origin = None

    def reset(self, sk) -> None:
        self.sk = sk

    def _reg(self, kind: str, obj) -> str:
        self.n += 1
        ident = f"{PREFIX[kind]}{self.n}"
        self.ents[ident] = obj
        self.kinds[ident] = kind
        return ident

    def mark(self) -> tuple:
        return (self.n, self.nd, dict(self.dims))

    def restore(self, mark: tuple) -> None:
        n, nd, dims = mark
        for ident in [i for i in self.ents if int(i[1:]) > n]:
            self.ents.pop(ident, None)
            self.kinds.pop(ident, None)
        self.n, self.nd, self.dims = n, nd, dims

    def P(self, v):
        if hasattr(v, "X") and hasattr(v, "Y"):
            return v
        if isinstance(v, str):
            return self.ref(v).Geometry
        if not isinstance(v, (list, tuple)) or len(v) not in (2, 3):
            raise ModelError(f"point {v!r} needs [x, y] (or [x, y, z] with model coords) in mm")
        x, y = _f(v[0], "x"), _f(v[1], "y")
        if len(v) == 3:
            if self.coords != "model":
                raise ModelError("a 3D point needs coords='model' on the sketch")
            q = self.sk.ModelToSketchSpace(self.tg.CreatePoint(x / 10, y / 10, _f(v[2], "z") / 10))
            return q
        return self.tg.CreatePoint2d(x / 10, y / 10)

    def PT(self, v):
        """A point or an existing sketch point (given by reference) for connecting geometry."""
        if isinstance(v, str):
            return self.ref(v)
        return self.P(v)

    def origin(self):
        if self._origin is None:
            self._origin = self.sk.AddByProjectingEntity(self.cd.WorkPoints.Item(1))
        return self._origin

    def ref(self, name: Any):
        if not isinstance(name, str):
            return name
        t = name.strip()
        if t.lower() in ("origin", "o"):
            return self.origin()
        base, _, part = t.partition(".")
        if base not in self.ents:
            raise ModelError(f"the sketch has no entity '{base}'; known: {', '.join(self.ents) or 'none'}")
        e = self.ents[base]
        if not part:
            return e
        kind = self.kinds[base]
        part = part.lower()
        try:
            if kind == "line":
                return {"start": e.StartSketchPoint, "end": e.EndSketchPoint}[part]
            if kind == "arc":
                return {"center": e.CenterSketchPoint, "start": e.StartSketchPoint, "end": e.EndSketchPoint}[part]
            if kind == "circle" and part == "center":
                return e.CenterSketchPoint
        except KeyError:
            pass
        raise ModelError(f"'{name}': {kind} has no point '{part}'")

    def _mid(self, a, b):
        return self.tg.CreatePoint2d((a.X + b.X) / 2, (a.Y + b.Y) / 2)

    def _construct(self, objs, construction: bool) -> None:
        if construction:
            for o in objs:
                try:
                    o.Construction = True
                except Exception:
                    pass

    def line(self, p: dict) -> dict:
        need(p, "start", "end")
        obj = self.sk.SketchLines.AddByTwoPoints(self.PT(p["start"]), self.PT(p["end"]))
        self._construct([obj], p.get("construction"))
        return {"id": self._reg("line", obj)}

    def polyline(self, p: dict) -> dict:
        pts = p.get("points")
        if not isinstance(pts, (list, tuple)) or len(pts) < 2:
            raise ModelError("polyline needs at least two points")
        ids, prev, first = [], None, None
        for i in range(len(pts) - 1):
            a = prev.EndSketchPoint if prev is not None else self.PT(pts[i])
            line = self.sk.SketchLines.AddByTwoPoints(a, self.PT(pts[i + 1]))
            self._construct([line], p.get("construction"))
            first = first or line
            prev = line
            ids.append(self._reg("line", line))
        if p.get("closed"):
            line = self.sk.SketchLines.AddByTwoPoints(prev.EndSketchPoint, first.StartSketchPoint)
            self._construct([line], p.get("construction"))
            ids.append(self._reg("line", line))
        return {"ids": ids}

    def arc(self, p: dict) -> dict:
        if p.get("through") is not None:
            need(p, "start", "through", "end")
            obj = self.sk.SketchArcs.AddByThreePoints(self.P(p["start"]), self.P(p["through"]), self.P(p["end"]))
        else:
            need(p, "center", "start", "end")
            obj = self.sk.SketchArcs.AddByCenterStartEndPoint(self.P(p["center"]), self.P(p["start"]),
                                                             self.P(p["end"]), bool(p.get("ccw", True)))
        self._construct([obj], p.get("construction"))
        return {"id": self._reg("arc", obj), "sweep_deg": round(math.degrees(abs(obj.SweepAngle)), 6)}

    def circle(self, p: dict) -> dict:
        if p.get("through") is not None or p.get("points"):
            a, b, c = p.get("points") or p["through"]
            obj = self.sk.SketchCircles.AddByThreePoints(self.P(a), self.P(b), self.P(c))
        else:
            need(p, "center")
            if p.get("radius") in (None, "") and p.get("diameter") in (None, ""):
                raise ModelError("missing radius or diameter; give the number, no default is assumed")
            r = _f(p["radius"], "radius") if p.get("radius") not in (None, "") else _f(p["diameter"], "diameter") / 2
            if r <= 0:
                raise ModelError("the radius must be positive")
            obj = self.sk.SketchCircles.AddByCenterRadius(self.P(p["center"]), r / 10)
        self._construct([obj], p.get("construction"))
        return {"id": self._reg("circle", obj)}

    def rect(self, p: dict) -> dict:
        if p.get("corner") is not None or p.get("center") is not None:
            need(p, "width", "height")
            w, h = _f(p["width"], "width"), _f(p["height"], "height")
            if w <= 0 or h <= 0:
                raise ModelError("width and height must be positive")
            if p.get("center") is not None:
                cx, cy = (_f(c, "center") for c in p["center"][:2])
                a, b = (cx - w / 2, cy - h / 2), (cx + w / 2, cy + h / 2)
            else:
                cx, cy = (_f(c, "corner") for c in p["corner"][:2])
                a, b = (cx, cy), (cx + w, cy + h)
            c1, c2 = self.P(list(a)), self.P(list(b))
        else:
            need(p, "p1", "p2")
            c1, c2 = self.P(p["p1"]), self.P(p["p2"])
        coll = self.sk.SketchLines.AddAsTwoPointRectangle(c1, c2)
        objs = [coll.Item(i) for i in range(1, coll.Count + 1)]
        self._construct(objs, p.get("construction"))
        return {"ids": [self._reg("line", o) for o in objs]}

    def slot(self, p: dict) -> dict:
        need(p, "start", "end", "width")
        coll = self.sk.AddStraightSlotByCenterToCenter(self.P(p["start"]), self.P(p["end"]), _f(p["width"], "width") / 10)
        ids = []
        for i in range(1, coll.Count + 1):
            o = coll.Item(i)
            ids.append(self._reg(_kind_of(o), o))
        return {"ids": ids}

    def polygon(self, p: dict) -> dict:
        need(p, "sides", "center")
        n = int(_f(p["sides"], "sides"))
        if n < 3:
            raise ModelError("a polygon needs at least 3 sides")
        c = self.P(p["center"])
        if p.get("vertex") is not None:
            v = self.P(p["vertex"])
        else:
            if p.get("radius") in (None, ""):
                raise ModelError("missing radius or vertex; give the number, no default is assumed")
            v = self.tg.CreatePoint2d(c.X + _f(p["radius"], "radius") / 10, c.Y)
        coll = self.sk.SketchLines.AddAsPolygon(n, c, v, bool(p.get("inscribed", True)))
        objs = [coll.Item(i) for i in range(1, coll.Count + 1)]
        self._construct(objs, p.get("construction"))
        return {"ids": [self._reg("line", o) for o in objs]}

    def spline(self, p: dict) -> dict:
        pts = p.get("points")
        if not isinstance(pts, (list, tuple)) or len(pts) < 2:
            raise ModelError("a spline needs at least two fit points")
        coll = self.app.TransientObjects.CreateObjectCollection()
        for q in pts:
            coll.Add(self.P(q))
        obj = self.sk.SketchSplines.Add(coll, 26369)
        self._construct([obj], p.get("construction"))
        return {"id": self._reg("spline", obj)}

    def point(self, p: dict) -> dict:
        need(p, "at")
        obj = self.sk.SketchPoints.Add(self.P(p["at"]), bool(p.get("hole_center")))
        self._construct([obj], p.get("construction"))
        return {"id": self._reg("point", obj)}

    def construction(self, p: dict) -> dict:
        need(p, "ids")
        value = p.get("value", True)
        for i in p["ids"] if isinstance(p["ids"], (list, tuple)) else [p["ids"]]:
            self.ref(i).Construction = bool(value)
        return {"ids": p["ids"], "construction": bool(value)}

    def project(self, entity) -> dict:
        """Project one entity, or every entity of a list (a face is projected edge by edge)."""
        objs = []
        for e in entity if isinstance(entity, list) else [entity]:
            got = self.sk.AddByProjectingEntity(e)
            objs += [got] if not hasattr(got, "Count") else [got.Item(i) for i in range(1, got.Count + 1)]
        ids = []
        for o in objs:
            ids.append(self._reg(_kind_of(o), o))
        return {"ids": ids}

    def constrain(self, p: dict) -> dict:
        kind = str(p.get("kind") or "").lower()
        if kind not in CONSTRAINTS:
            raise ModelError(f"constraint '{kind}' is unknown; use {', '.join(CONSTRAINTS)}")
        gc = self.sk.GeometricConstraints
        a = self.ref(p["a"]) if p.get("a") is not None else None
        b = self.ref(p["b"]) if p.get("b") is not None else None
        if a is None:
            raise ModelError("a constraint needs entity 'a'")
        two = {"coincident", "parallel", "perpendicular", "tangent", "concentric", "equal", "collinear", "midpoint"}
        if kind in two and b is None:
            raise ModelError(f"{kind} needs two entities 'a' and 'b'")
        if kind == "coincident":
            try:
                c = gc.AddCoincident(a, b)
            except Exception as e:
                if _same_point(a, b):
                    return {"constraint": kind, "count": gc.Count, "note": "points already coincident"}
                raise ModelError(f"Inventor refused the coincident constraint ({_com_text(e)})") from e
        elif kind == "horizontal":
            c = gc.AddHorizontalAlign(a, b) if b is not None else gc.AddHorizontal(a, False)
        elif kind == "vertical":
            c = gc.AddVerticalAlign(a, b) if b is not None else gc.AddVertical(a, False)
        elif kind == "parallel":
            c = gc.AddParallel(a, b, False, False)
        elif kind == "perpendicular":
            c = gc.AddPerpendicular(a, b, False, False)
        elif kind == "tangent":
            c = gc.AddTangent(a, b)
        elif kind == "concentric":
            c = gc.AddConcentric(a, b)
        elif kind == "equal":
            ka = self.kinds.get(str(p["a"]).split(".")[0], "")
            c = gc.AddEqualLength(a, b) if ka == "line" else gc.AddEqualRadius(a, b)
        elif kind == "symmetric":
            if b is None or p.get("axis") is None:
                raise ModelError("symmetric needs entities 'a', 'b' and a symmetry 'axis' line")
            c = gc.AddSymmetry(a, b, self.ref(p["axis"]))
        elif kind == "midpoint":
            c = gc.AddMidpoint(a, b)
        elif kind == "collinear":
            c = gc.AddCollinear(a, b, False, False)
        else:
            c = gc.AddGround(a)
        return {"constraint": kind, "count": gc.Count}

    def _text_point(self, a, b=None):
        pa = _geo(a)
        pb = _geo(b) if b is not None else pa
        m = self._mid(pa, pb)
        return self.tg.CreatePoint2d(m.X, m.Y + 0.5 + 0.1 * (self.nd % 5))

    def dimension(self, p: dict) -> dict:
        kind = str(p.get("kind") or "").lower()
        if kind in ("", "length"):
            kind = "distance"
        need(p, "value") if not p.get("driven") else None
        dc = self.sk.DimensionConstraints
        driven = bool(p.get("driven"))
        if kind == "distance":
            need(p, "a")
            a = self.ref(p["a"])
            if p.get("b") is None:
                if self.kinds.get(str(p["a"]).split(".")[0]) != "line":
                    raise ModelError("distance on one entity needs a line; give 'b' for two points")
                pa, pb = a.StartSketchPoint, a.EndSketchPoint
            else:
                pa, pb = a, self.ref(p["b"])
            orient = ORIENT.get(str(p.get("orientation") or "aligned").lower())
            if orient is None:
                raise ModelError("orientation must be aligned, horizontal or vertical")
            d = dc.AddTwoPointDistance(pa, pb, orient, self._text_point(pa, pb), driven)
            value = f"{_f(p['value'], 'value'):g} mm" if not driven and _isnum(p["value"]) else p.get("value")
        elif kind in ("radius", "diameter"):
            need(p, "a")
            a = self.ref(p["a"])
            at = self._text_point(a.CenterSketchPoint if hasattr(a, "CenterSketchPoint") else a)
            d = dc.AddRadius(a, at, driven) if kind == "radius" else dc.AddDiameter(a, at, driven)
            value = f"{_f(p['value'], 'value'):g} mm" if not driven and _isnum(p["value"]) else p.get("value")
        elif kind == "angle":
            need(p, "a", "b")
            a, b = self.ref(p["a"]), self.ref(p["b"])
            d = dc.AddTwoLineAngle(a, b, self._text_point(a.StartSketchPoint, b.EndSketchPoint), driven)
            value = f"{_f(p['value'], 'value'):g} deg" if not driven and _isnum(p["value"]) else p.get("value")
        else:
            raise ModelError(f"dimension '{kind}' is unknown; use distance, radius, diameter, angle")
        self.nd += 1
        ident = f"d{self.nd}"
        if not driven:
            d.Parameter.Expression = str(value)
        if p.get("name"):
            d.Parameter.Name = str(p["name"])
        self.dims[ident] = d
        measured = None if driven else self._measure_dim(kind, p, pa if kind == "distance" else a,
                                                          pb if kind == "distance" else (b if kind == "angle" else None))
        return {"id": ident, "name": d.Parameter.Name, "expression": d.Parameter.Expression,
                "value": self.dim_value(d), "measured": measured, "kind": kind}

    def _measure_dim(self, kind: str, p: dict, a, b) -> float:
        """Dimension value re-read from the solved sketch geometry, in mm or degrees."""
        if kind == "distance":
            ga, gb = a.Geometry, b.Geometry
            dx, dy = (gb.X - ga.X) * 10, (gb.Y - ga.Y) * 10
            orient = str(p.get("orientation") or "aligned").lower()
            return abs(dx) if orient == "horizontal" else abs(dy) if orient == "vertical" else math.hypot(dx, dy)
        if kind == "radius":
            return a.Radius * 10
        if kind == "diameter":
            return a.Radius * 20
        da = _dir(a)
        db = _dir(b)
        c = (da[0] * db[0] + da[1] * db[1]) / (math.hypot(*da) * math.hypot(*db))
        return math.degrees(math.acos(max(-1.0, min(1.0, c))))

    def dim_value(self, d) -> float:
        par = d.Parameter
        v = par.Value
        units = str(getattr(par, "Units", "") or "")
        return math.degrees(v) if units in ("deg", "degree", "rad") or "deg" in units else v * 10.0

    def dim(self, key: str):
        if key in self.dims:
            return self.dims[key]
        for d in self.dims.values():
            if d.Parameter.Name == key:
                return d
        raise ModelError(f"dimension '{key}' does not exist in sketch {self.name}")

    def edit_dim(self, p: dict) -> dict:
        need(p, "dim", "value")
        d = self.dim(str(p["dim"]))
        unit = "deg" if "deg" in str(getattr(d.Parameter, "Units", "")) else "mm"
        d.Parameter.Expression = f"{_f(p['value'], 'value'):g} {unit}" if _isnum(p["value"]) else str(p["value"])
        return {"dim": p["dim"], "expression": d.Parameter.Expression, "value": self.dim_value(d)}

    def status(self) -> dict:
        out = measure.sketch_status(self.sk)
        out["entities"] = list(self.ents)
        out["dimensions_list"] = {k: {"name": d.Parameter.Name, "value": self.dim_value(d)}
                                  for k, d in self.dims.items()}
        return out

    def entity_geometry(self) -> dict:
        """Measured geometry of every entity in mm, for verification."""
        out = {}
        for ident, o in self.ents.items():
            k = self.kinds[ident]
            try:
                if k == "line":
                    a, b = o.StartSketchPoint.Geometry, o.EndSketchPoint.Geometry
                    out[ident] = {"start": [a.X * 10, a.Y * 10], "end": [b.X * 10, b.Y * 10],
                                  "length": math.hypot(b.X - a.X, b.Y - a.Y) * 10}
                elif k == "circle":
                    c = o.CenterSketchPoint.Geometry
                    out[ident] = {"center": [c.X * 10, c.Y * 10], "radius": o.Radius * 10}
                elif k == "arc":
                    c = o.CenterSketchPoint.Geometry
                    out[ident] = {"center": [c.X * 10, c.Y * 10], "radius": o.Radius * 10,
                                  "sweep_deg": math.degrees(o.SweepAngle)}
                elif k == "point":
                    g = o.Geometry
                    out[ident] = {"at": [g.X * 10, g.Y * 10]}
            except Exception:
                pass
        return out

    def profile(self, selection=None):
        """Closed profile for features: all loops, or only those containing the given entities."""
        if not selection or selection == "all":
            return self.sk.Profiles.AddForSolid(True)
        ids = selection if isinstance(selection, (list, tuple)) else [selection]
        coll = self.app.TransientObjects.CreateObjectCollection()
        for i in ids:
            coll.Add(self.ref(i))
        return self.sk.Profiles.AddForSolid(True, coll)


def _dir(line):
    a, b = line.StartSketchPoint.Geometry, line.EndSketchPoint.Geometry
    return (b.X - a.X, b.Y - a.Y)


def _same_point(a, b) -> bool:
    try:
        ga, gb = a.Geometry, b.Geometry
        return abs(ga.X - gb.X) < 1e-9 and abs(ga.Y - gb.Y) < 1e-9
    except Exception:
        return False


def _com_text(e: Exception) -> str:
    args = getattr(e, "args", ())
    if len(args) >= 3 and isinstance(args[2], tuple) and len(args[2]) > 2 and args[2][2]:
        return str(args[2][2]).strip()
    return str(e)


def _isnum(v) -> bool:
    try:
        float(str(v).replace(",", "."))
        return True
    except ValueError:
        return False


def _geo(o):
    g = o.Geometry if hasattr(o, "Geometry") else o
    if hasattr(g, "X") and hasattr(g, "Y"):
        return g
    if hasattr(o, "CenterSketchPoint"):
        return o.CenterSketchPoint.Geometry
    return o.StartSketchPoint.Geometry


def _kind_of(o) -> str:
    if hasattr(o, "CenterSketchPoint"):
        return "arc" if hasattr(o, "StartSketchPoint") else "circle"
    if hasattr(o, "StartSketchPoint"):
        return "line"
    g = getattr(o, "Geometry", None)
    if g is not None and hasattr(g, "X") and not hasattr(g, "Z"):
        return "point"
    return "spline"

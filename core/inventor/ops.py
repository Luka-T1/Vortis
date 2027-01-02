"""Modeling operations on the active Inventor part.

Lengths come in millimetres and are passed to Inventor as expressions, so a
user parameter name works anywhere a number does. Every operation runs in one
transaction: one voice command is one undo step.
"""
from __future__ import annotations

import math
import re
from contextlib import contextmanager
from typing import Any, Iterable, Optional

from core.inventor import axes

PART_DOCUMENT = 12290
JOIN, CUT, INTERSECT, NEW_BODY = 20481, 20482, 20483, 20485
POSITIVE, NEGATIVE, SYMMETRIC = 20993, 20994, 20995
MILLIMETER = 11269
OPERATIONS = {"join": JOIN, "cut": CUT, "intersect": INTERSECT, "new_body": NEW_BODY}
DIRECTIONS = {"up": POSITIVE, "positive": POSITIVE, "down": NEGATIVE, "negative": NEGATIVE,
              "both": SYMMETRIC, "symmetric": SYMMETRIC}
PLANES = {"yz": 1, "xz": 2, "xy": 3}
FAR_SIDES, NEAR_SIDES = ("top", "back", "right"), ("bottom", "front", "left")
EPS = 1e-4

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


class ModelError(ValueError):
    pass


def expr(value: Any, unit: str = "mm") -> str:
    if isinstance(value, (int, float)):
        return f"{float(value):g} {unit}"
    text = str(value or "").strip()
    if not text:
        raise ModelError("missing dimension")
    try:
        return f"{float(text.replace(',', '.')):g} {unit}"
    except ValueError:
        return text


def cm(mm: Any) -> float:
    try:
        return float(str(mm).replace(",", ".")) / 10.0
    except ValueError as e:
        raise ModelError(f"dimension '{mm}' is not a number") from e


def part(app):
    doc = app.ActiveDocument
    if doc is None or doc.DocumentType != PART_DOCUMENT:
        raise ModelError("no open part (.ipt); say 'new part'")
    return doc, doc.ComponentDefinition


class _OtherDimension(Exception):
    pass


class Transaction:
    def __init__(self, app, doc, name: str):
        self.app, self.doc, self.name = app, doc, name
        self.tx = None

    def __enter__(self):
        try:
            self.tx = self.app.TransactionManager.StartTransaction(self.doc, f"Vortis: {self.name}")
        except Exception:
            self.tx = None
        return self

    def __exit__(self, exc_type, *_):
        if self.tx is None:
            return False
        if exc_type is None:
            self.tx.End()
        else:
            try:
                self.tx.Abort()
            except Exception:
                pass
        return False


def new_part(app, name: str = "") -> str:
    template = app.FileManager.GetTemplateFile(PART_DOCUMENT)
    doc = app.Documents.Add(PART_DOCUMENT, template, True)
    try:
        doc.UnitsOfMeasure.LengthUnits = MILLIMETER
    except Exception:
        pass
    if name:
        try:
            doc.DisplayName = name
        except Exception:
            pass
    return "new part"


def bounds(cd) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    boxes = []
    try:
        for i in range(1, cd.SurfaceBodies.Count + 1):
            boxes.append(cd.SurfaceBodies.Item(i).RangeBox)
    except Exception:
        boxes = []
    if not boxes:
        boxes = [cd.RangeBox]
    lo = tuple(min(getattr(b.MinPoint, k) for b in boxes) for k in "XYZ")
    hi = tuple(max(getattr(b.MaxPoint, k) for b in boxes) for k in "XYZ")
    return lo, hi


def cut_regions(cd) -> list[tuple[float, float, float, float]]:
    try:
        body = cd.SurfaceBodies.Item(1)
        faces = [body.Faces.Item(i) for i in range(1, body.Faces.Count + 1)]
    except Exception:
        return []
    lo, hi = bounds(cd)
    tol = 1e-4
    out = []
    for f in faces:
        r = f.Evaluator.RangeBox
        a, b = (r.MinPoint.X, r.MinPoint.Y, r.MinPoint.Z), (r.MaxPoint.X, r.MaxPoint.Y, r.MaxPoint.Z)
        outer = any(b[k] - a[k] < tol and (abs(a[k] - lo[k]) < tol or abs(a[k] - hi[k]) < tol) for k in range(3))
        if not outer:
            out.append((a[0] * 10, a[1] * 10, b[0] * 10, b[1] * 10))
    return out


def has_body(cd) -> bool:
    try:
        return cd.SurfaceBodies.Count > 0
    except Exception:
        return False


def sketch_plane(cd, plane: str = "xy", offset_mm: Any = 0, on: str = ""):
    plane = (plane or "xy").lower()
    if plane in ("top", "bottom", "front", "back", "left", "right"):
        on, plane = plane, {"top": "xy", "bottom": "xy", "front": "xz", "back": "xz",
                            "left": "yz", "right": "yz"}[plane]
    if plane not in PLANES:
        raise ModelError(f"plane '{plane}' does not exist; use xy, xz, yz, top, bottom")
    base = cd.WorkPlanes.Item(PLANES[plane])
    offset = cm(offset_mm or 0)
    if on and has_body(cd):
        lo, hi = bounds(cd)
        axis = {"xy": 2, "xz": 1, "yz": 0}[plane]
        offset += hi[axis] if on in FAR_SIDES else lo[axis]
    if abs(offset) < EPS:
        return cd.Sketches.Add(base)
    wp = cd.WorkPlanes.AddByPlaneAndOffset(base, offset)
    wp.Visible = False
    return cd.Sketches.Add(wp)


def _point(app, x_mm: Any, y_mm: Any):
    return app.TransientGeometry.CreatePoint2d(cm(x_mm or 0), cm(y_mm or 0))


def draw(app, sk, shape: str, p: dict) -> None:
    cx, cy = p.get("x", 0), p.get("y", 0)
    if shape == "rectangle":
        w, d = cm(p["width"]), cm(p.get("depth", p["width"]))
        x0, y0 = cm(cx) - w / 2, cm(cy) - d / 2
        tg = app.TransientGeometry
        sk.SketchLines.AddAsTwoPointRectangle(tg.CreatePoint2d(x0, y0), tg.CreatePoint2d(x0 + w, y0 + d))
    elif shape == "circle":
        sk.SketchCircles.AddByCenterRadius(_point(app, cx, cy), cm(p["diameter"]) / 2)
    elif shape == "polygon":
        sides = int(p.get("sides") or 6)
        if not 3 <= sides <= 64:
            raise ModelError("a polygon has 3 to 64 sides")
        r = cm(p["diameter"]) / 2
        tg = app.TransientGeometry
        c = _point(app, cx, cy)
        sk.SketchLines.AddAsPolygon(sides, c, tg.CreatePoint2d(c.X + r, c.Y), True)
    elif shape == "slot":
        length, width = cm(p["length"]), cm(p["width"])
        r = width / 2
        tg = app.TransientGeometry
        x, y = cm(cx), cm(cy)
        a, b = x - length / 2 + r, x + length / 2 - r
        if b <= a:
            raise ModelError("a slot must be longer than it is wide")
        lines = sk.SketchLines
        top = lines.AddByTwoPoints(tg.CreatePoint2d(a, y + r), tg.CreatePoint2d(b, y + r))
        bot = lines.AddByTwoPoints(tg.CreatePoint2d(b, y - r), tg.CreatePoint2d(a, y - r))
        arcs = sk.SketchArcs
        arcs.AddByCenterStartEndPoint(tg.CreatePoint2d(b, y), top.EndSketchPoint, bot.StartSketchPoint, False)
        arcs.AddByCenterStartEndPoint(tg.CreatePoint2d(a, y), bot.EndSketchPoint, top.StartSketchPoint, False)
    else:
        raise ModelError(f"shape '{shape}' does not exist")


def extrude(app, shape: str, p: dict) -> str:
    doc, cd = part(app)
    body = has_body(cd)
    op_name = str(p.get("operation") or ("join" if body else "new_body")).lower()
    if op_name not in OPERATIONS:
        raise ModelError(f"operation '{op_name}' does not exist")
    if not body:
        if op_name in ("cut", "intersect"):
            raise ModelError("no body to cut")
        op_name = "new_body"
    through = str(p.get("distance", "")).lower() in ("through", "kroz", "all", "through_all")
    on = str(p.get("on") or "").lower()
    if not on and op_name == "cut" and body and not p.get("plane"):
        on = "top"
    direction = DIRECTIONS.get(str(p.get("direction") or "").lower())
    if direction is None:
        plane = str(p.get("plane") or "").lower()
        side = plane if plane in FAR_SIDES + NEAR_SIDES else on
        inward = op_name in ("cut", "intersect")
        into_body = NEGATIVE if side in FAR_SIDES else POSITIVE
        out_of_body = NEGATIVE if side in NEAR_SIDES and body else POSITIVE
        direction = into_body if inward else out_of_body
    with Transaction(app, doc, f"{op_name} {shape}"):
        sk = sketch_plane(cd, p.get("plane") or "xy", p.get("offset", 0), on)
        draw(app, sk, shape, p)
        profile = sk.Profiles.AddForSolid()
        feats = cd.Features.ExtrudeFeatures
        definition = feats.CreateExtrudeDefinition(profile, OPERATIONS[op_name])
        if through:
            definition.SetThroughAllExtent(direction)
        else:
            definition.SetDistanceExtent(expr(p.get("distance")), direction)
        feats.Add(definition)
    what = {"join": "joined", "cut": "cut", "new_body": "new body", "intersect": "intersected"}[op_name]
    size = "through all" if through else expr(p.get("distance"))
    return f"{shape} {what}, {size}"


def revolve(app, p: dict) -> str:
    doc, cd = part(app)
    angle = p.get("angle", 360)
    with Transaction(app, doc, "revolve"):
        sk = sketch_plane(cd, p.get("plane") or "xz")
        tg = app.TransientGeometry
        r_in, r_out = cm(p.get("inner_diameter", 0)) / 2, cm(p["diameter"]) / 2
        h = cm(p["height"])
        sk.SketchLines.AddAsTwoPointRectangle(tg.CreatePoint2d(r_in, 0), tg.CreatePoint2d(r_out, h))
        axis = cd.WorkAxes.Item(3)
        feats = cd.Features.RevolveFeatures
        op = OPERATIONS.get(str(p.get("operation") or ("join" if has_body(cd) else "new_body")), JOIN)
        profile = sk.Profiles.AddForSolid()
        if float(angle) >= 360:
            feats.AddFull(profile, axis, op)
        else:
            feats.AddByAngle(profile, axis, expr(angle, "deg"), POSITIVE, op)
    return "revolved body"


class _Box:
    def __init__(self, x, y, z):
        self.X, self.Y, self.Z = x, y, z


def _extent(edge):
    try:
        p, q = edge.StartVertex.Point, edge.StopVertex.Point
    except Exception:
        p = q = edge.PointOnEdge
    lo = _Box(min(p.X, q.X), min(p.Y, q.Y), min(p.Z, q.Z))
    hi = _Box(max(p.X, q.X), max(p.Y, q.Y), max(p.Z, q.Z))
    return lo, hi


def _edges(app, cd, which: str):
    which = (which or "all").lower()
    body = cd.SurfaceBodies.Item(1)
    lo, hi = bounds(cd)
    coll = app.TransientObjects.CreateEdgeCollection()
    tol = 1e-3
    for i in range(1, body.Edges.Count + 1):
        e = body.Edges.Item(i)
        a, b = _extent(e)
        dz, dxy = b.Z - a.Z, max(b.X - a.X, b.Y - a.Y)
        flat = dz < tol
        pick = (which == "all"
                or (which == "top" and flat and abs(a.Z - hi[2]) < tol)
                or (which == "bottom" and flat and abs(a.Z - lo[2]) < tol)
                or (which == "vertical" and dxy < tol and dz > tol)
                or (which == "outer" and (abs(a.Z - hi[2]) < tol or abs(b.Z - lo[2]) < tol or dxy < tol)))
        if pick:
            coll.Add(e)
    if coll.Count == 0:
        raise ModelError(f"no '{which}' edges")
    return coll


def _nth_face(cd, n: int):
    k = 0
    for b in range(1, cd.SurfaceBodies.Count + 1):
        faces = cd.SurfaceBodies.Item(b).Faces
        for f in range(1, faces.Count + 1):
            k += 1
            if k == n:
                return faces.Item(f)
    raise ModelError("that face no longer exists")


def pull_face(app, p: dict) -> str:
    doc, cd = part(app)
    face = _nth_face(cd, int(p["face"]))
    distance = float(p["distance"])
    if abs(distance) < 0.01:
        raise ModelError("the distance is too small")
    try:
        face.Geometry.Normal
    except Exception:
        raise ModelError("only flat faces can be pushed or pulled")
    with Transaction(app, doc, "push pull"):
        sk = cd.Sketches.Add(face)
        for i in range(1, face.EdgeLoops.Count + 1):
            loop = face.EdgeLoops.Item(i)
            for j in range(1, loop.Edges.Count + 1):
                sk.AddByProjectingEntity(loop.Edges.Item(j))
        profile = sk.Profiles.AddForSolid()
        feats = cd.Features.ExtrudeFeatures
        grow = distance > 0
        definition = feats.CreateExtrudeDefinition(profile, OPERATIONS["join" if grow else "cut"])
        definition.SetDistanceExtent(expr(abs(distance)), POSITIVE if grow else NEGATIVE)
        feats.Add(definition)
    return f"face {'pulled out' if grow else 'pushed in'} {expr(abs(distance))}"


def fillet(app, p: dict) -> str:
    doc, cd = part(app)
    if not has_body(cd):
        raise ModelError("no body")
    with Transaction(app, doc, "fillet"):
        edges = _edges(app, cd, p.get("edges"))
        cd.Features.FilletFeatures.AddSimple(edges, expr(p["radius"]))
    return f"fillet {expr(p['radius'])}, {edges.Count} edges"


def chamfer(app, p: dict) -> str:
    doc, cd = part(app)
    if not has_body(cd):
        raise ModelError("no body")
    with Transaction(app, doc, "chamfer"):
        edges = _edges(app, cd, p.get("edges"))
        cd.Features.ChamferFeatures.AddUsingDistance(edges, expr(p["distance"]))
    return f"chamfer {expr(p['distance'])}, {edges.Count} edges"


def shell(app, p: dict) -> str:
    doc, cd = part(app)
    if not has_body(cd):
        raise ModelError("no body")
    open_face = (p.get("open") or "top").lower()
    with Transaction(app, doc, "shell"):
        body = cd.SurfaceBodies.Item(1)
        lo, hi = bounds(cd)
        faces = app.TransientObjects.CreateFaceCollection()
        if open_face != "none":
            target = hi[2] if open_face == "top" else lo[2]
            for i in range(1, body.Faces.Count + 1):
                f = body.Faces.Item(i)
                r = f.Evaluator.RangeBox
                if r.MaxPoint.Z - r.MinPoint.Z < 1e-3 and abs(r.MinPoint.Z - target) < 1e-3:
                    faces.Add(f)
        feats = cd.Features.ShellFeatures
        definition = feats.CreateShellDefinition(faces, expr(p["thickness"]))
        feats.Add(definition)
    return f"shell {expr(p['thickness'])}"


def _last_feature(cd):
    feats = cd.Features
    if feats.Count == 0:
        raise ModelError("no feature to pattern")
    return feats.Item(feats.Count)


def pattern(app, p: dict) -> str:
    doc, cd = part(app)
    count = int(p.get("count") or 0)
    if count < 2:
        raise ModelError("count must be at least 2")
    with Transaction(app, doc, "pattern"):
        parents = app.TransientObjects.CreateObjectCollection()
        parents.Add(_last_feature(cd))
        if (p.get("kind") or "circular") == "circular":
            axis = cd.WorkAxes.Item(3)
            cd.Features.CircularPatternFeatures.Add(parents, axis, True, count,
                                                    expr(p.get("angle", 360), "deg"), True)
            return f"circular pattern, {count} pcs"
        axis = cd.WorkAxes.Item(1 if (p.get("axis") or "x") == "x" else 2)
        cd.Features.RectangularPatternFeatures.Add(parents, axis, True, count, expr(p["spacing"]))
    return f"rectangular pattern, {count} pcs"


def holes(app, p: dict) -> str:
    doc, cd = part(app)
    points = p.get("points") or []
    if not points:
        raise ModelError("no hole positions")
    if not has_body(cd):
        raise ModelError("no body to cut")
    d = cm(p["diameter"]) / 2
    through = str(p.get("depth", "through")).lower() in ("through", "all")
    with Transaction(app, doc, f"{len(points)} holes"):
        sk = sketch_plane(cd, "xy", 0, "top")
        for x, y in points:
            sk.SketchCircles.AddByCenterRadius(_point(app, x, y), d)
        profile = sk.Profiles.AddForSolid()
        feats = cd.Features.ExtrudeFeatures
        definition = feats.CreateExtrudeDefinition(profile, CUT)
        if through:
            definition.SetThroughAllExtent(NEGATIVE)
        else:
            definition.SetDistanceExtent(expr(p["depth"]), NEGATIVE)
        feats.Add(definition)
    return f"{len(points)} holes {float(p['diameter']):g} mm"


@contextmanager
def frozen(app):
    try:
        app.ScreenUpdating = False
    except Exception:
        pass
    try:
        yield
    finally:
        try:
            app.ScreenUpdating = True
        except Exception:
            pass


def _sk_point(app, sk, x_mm: Any, y_mm: Any, z_mm: Any):
    tg = app.TransientGeometry
    return sk.ModelToSketchSpace(tg.CreatePoint(cm(x_mm), cm(y_mm), cm(z_mm)))


def _nearest(points, target):
    return min(points, key=lambda s: (s.Geometry.X - target.X) ** 2 + (s.Geometry.Y - target.Y) ** 2)


def channel(app, p: dict) -> str:
    doc, cd = part(app)
    if not has_body(cd):
        raise ModelError("no body to cut")
    lo, hi = bounds(cd)
    top = hi[2] * 10
    w, depth = float(p["width"]), float(p["depth"])
    sag = max(0.0, min(float(p.get("floor_sag") or 0), depth - 0.5, w / 2))
    y0 = float(p.get("y") or 0)
    if w <= 0 or depth <= 0:
        raise ModelError("a channel needs a width and a depth")
    if w >= (hi[1] - lo[1]) * 10 - 2:
        raise ModelError("the channel is wider than the part")
    floor = top - depth
    side = floor + sag
    above = top + 2
    with Transaction(app, doc, "channel"):
        sk = cd.Sketches.Add(cd.WorkPlanes.Item(PLANES["yz"]))
        lines = sk.SketchLines
        left_b, right_b = _sk_point(app, sk, 0, y0 - w / 2, side), _sk_point(app, sk, 0, y0 + w / 2, side)
        left_t, right_t = _sk_point(app, sk, 0, y0 - w / 2, above), _sk_point(app, sk, 0, y0 + w / 2, above)
        if sag > EPS:
            mid = _sk_point(app, sk, 0, y0, floor)
            arc = sk.SketchArcs.AddByThreePoints(left_b, mid, right_b)
            ends = (arc.StartSketchPoint, arc.EndSketchPoint)
            lb, rb = _nearest(ends, left_b), _nearest(ends, right_b)
        else:
            bottom = lines.AddByTwoPoints(left_b, right_b)
            lb, rb = bottom.StartSketchPoint, bottom.EndSketchPoint
        a = lines.AddByTwoPoints(lb, left_t)
        b = lines.AddByTwoPoints(rb, right_t)
        lines.AddByTwoPoints(a.EndSketchPoint, b.EndSketchPoint)
        profile = sk.Profiles.AddForSolid()
        feats = cd.Features.ExtrudeFeatures
        definition = feats.CreateExtrudeDefinition(profile, CUT)
        definition.SetThroughAllExtent(SYMMETRIC)
        feats.Add(definition)
    shape = f", rounded floor {sag:g} mm deep" if sag > EPS else ""
    return f"channel {w:g} mm wide, {depth:g} mm deep{shape}"


def counterbored_holes(app, p: dict) -> str:
    doc, cd = part(app)
    points = p.get("points") or []
    if not points or not has_body(cd):
        raise ModelError("no hole positions" if not points else "no body to cut")
    d, cd_mm, c_depth = float(p["diameter"]), float(p.get("cbore_diameter") or 0), float(p.get("cbore_depth") or 0)
    z = p.get("z")
    if cd_mm and cd_mm <= d:
        raise ModelError("the counterbore must be wider than the hole")
    feats = cd.Features.ExtrudeFeatures

    def ring(dia: float, depth):
        sk = sketch_plane(cd, "xy", z) if z is not None else sketch_plane(cd, "xy", 0, "top")
        for x, y in points:
            sk.SketchCircles.AddByCenterRadius(_point(app, x, y), cm(dia) / 2)
        definition = feats.CreateExtrudeDefinition(sk.Profiles.AddForSolid(), CUT)
        if depth is None:
            definition.SetThroughAllExtent(NEGATIVE)
        else:
            definition.SetDistanceExtent(expr(depth), NEGATIVE)
        feats.Add(definition)

    with Transaction(app, doc, f"{len(points)} counterbored holes"):
        if cd_mm and c_depth:
            ring(cd_mm, c_depth)
        ring(d, None)
    bore = f", counterbore {cd_mm:g} x {c_depth:g} mm" if cd_mm and c_depth else ""
    return f"{len(points)} holes {d:g} mm{bore}"


def engrave(app, p: dict) -> str:
    doc, cd = part(app)
    if not has_body(cd):
        raise ModelError("no body to engrave")
    text = str(p.get("text") or "").strip()[:20]
    if not text:
        raise ModelError("no text to engrave")
    height, depth = float(p.get("height") or 5), float(p.get("depth") or 0.5)
    x, y = float(p.get("x") or 0), float(p.get("y") or 0)
    with Transaction(app, doc, f"engrave {text}"):
        sk = sketch_plane(cd, "xy", 0, "top")
        width = height * 0.62 * len(text)
        anchor = _point(app, x - width / 2, y + height / 2)
        tb = sk.TextBoxes.AddFitted(anchor, text)
        try:
            if abs(tb.Style.FontSize - cm(height)) > EPS:
                tb.Style.FontSize = cm(height)
                tb.Delete()
                tb = sk.TextBoxes.AddFitted(anchor, text)
        except Exception as e:
            print(f"[Inventor] text size: {e}")
        coll = app.TransientObjects.CreateObjectCollection()
        coll.Add(tb)
        profile = sk.Profiles.AddForSolid(False, coll)
        cd.Features.EmbossFeatures.AddEngraveFromFace(profile, expr(depth), NEGATIVE)
    return f"'{text}' engraved {height:g} mm high, {depth:g} mm deep"


def mirror(app, p: dict) -> str:
    doc, cd = part(app)
    plane = str(p.get("plane") or "yz").lower()
    if plane not in PLANES:
        raise ModelError(f"plane '{plane}' does not exist; use yz, xz or xy")
    with Transaction(app, doc, "mirror"):
        parents = app.TransientObjects.CreateObjectCollection()
        parents.Add(_last_feature(cd))
        mirrors = cd.Features.MirrorFeatures
        base = cd.WorkPlanes.Item(PLANES[plane])
        try:
            definition = mirrors.CreateDefinition(parents, base)
        except AttributeError:
            mirrors.Add(parents, base)
        else:
            mirrors.AddByDefinition(definition)
    return f"mirrored across {plane.upper()}"


MATERIALS = {
    "al7075": ("aluminium 7075-T6", ("Aluminum 7075-T6", "Aluminum 7075", "Aluminium 7075-T6", "Aluminum 6061")),
    "ti64": ("titanium 6Al-4V", ("Titanium 6Al-4V", "Titanium Alloy", "Titanium")),
    "cfrp": ("carbon fibre", ("Carbon Fiber", "Carbon Fibre", "Composite, Carbon Fiber")),
    "steel4340": ("steel 4340", ("Steel AISI 4340", "Steel, Alloy", "Steel, High Strength Low Alloy", "Steel")),
}


def _asset(collection, names):
    for name in names:
        try:
            return collection.Item(name)
        except Exception:
            continue
    words = [n.lower() for n in names]
    try:
        for i in range(1, collection.Count + 1):
            a = collection.Item(i)
            title = str(getattr(a, "DisplayName", "") or getattr(a, "Name", "")).lower()
            if any(w in title for w in words):
                return a
    except Exception:
        pass
    return None


def set_material(app, p: dict) -> str:
    doc, _ = part(app)
    key = str(p.get("material") or "").lower().replace(" ", "").replace("-", "")
    if key not in MATERIALS:
        raise ModelError(f"material '{key}' is not in the list: {', '.join(MATERIALS)}")
    label, names = MATERIALS[key]
    asset = _asset(doc.MaterialAssets, names)
    if asset is None:
        found = _asset(app.ActiveMaterialLibrary.MaterialAssets, names)
        if found is None:
            raise ModelError(f"{label} is not in the material library")
        asset = found.CopyTo(doc)
    with Transaction(app, doc, f"material {label}"):
        doc.ActiveMaterial = asset
        doc.Update()
    used = str(getattr(asset, "DisplayName", "") or names[0])
    if used.lower() == names[0].lower():
        return f"material {used}"
    return f"material {used}, the closest to {label} in this library"


def image_underlay(app, p: dict) -> str:
    doc, cd = part(app)
    path = str(p.get("path") or "")
    if not path:
        raise ModelError("no image")
    with Transaction(app, doc, "reference image"):
        sk = sketch_plane(cd, p.get("plane") or "xy", 0, p.get("on") or "")
        image = sk.SketchImages.Add(path, _point(app, 0, 0), False)
        width = p.get("width")
        if width:
            try:
                scale = cm(width) / image.Width
                image.Width = cm(width)
                image.Height = image.Height * scale
            except Exception:
                pass
    return "reference image placed" + (f", {float(width):g} mm wide" if width else "")


def set_parameter(app, p: dict) -> str:
    doc, cd = part(app)
    name = str(p.get("name") or "").strip()
    if not _NAME.match(name):
        raise ModelError("parameter name: letters, digits and _")
    value = expr(p.get("value"))
    params = cd.Parameters
    with Transaction(app, doc, f"param {name}"):
        try:
            params.Item(name).Expression = value
            verb = "changed"
        except Exception:
            params.UserParameters.AddByExpression(name, value, "mm")
            verb = "added"
        doc.Update()
    return f"parameter {name} = {value} {verb}"


def list_parameters(app) -> list[tuple[str, str]]:
    _, cd = part(app)
    out = []
    for group in (cd.Parameters.UserParameters, cd.Parameters.ModelParameters):
        for i in range(1, group.Count + 1):
            prm = group.Item(i)
            out.append((prm.Name, prm.Expression))
    return out


def undo(app, steps: int = 1) -> str:
    for _ in range(max(1, int(steps))):
        try:
            app.TransactionManager.UndoTransaction()
        except Exception:
            app.CommandManager.ControlDefinitions.Item("AppUndoCmd").Execute()
    return "undone"


def redo(app, steps: int = 1) -> str:
    for _ in range(max(1, int(steps))):
        try:
            app.TransactionManager.RedoTransaction()
        except Exception:
            app.CommandManager.ControlDefinitions.Item("AppRedoCmd").Execute()
    return "redone"


def save(app, path: str = "") -> str:
    doc = app.ActiveDocument
    if doc is None:
        raise ModelError("no open document")
    if path:
        doc.SaveAs(path, False)
    elif doc.FullFileName:
        doc.Save()
    else:
        raise ModelError("the part has no name yet; say where to save it")
    return f"saved {doc.FullFileName}"


def export(app, path: str) -> str:
    doc = app.ActiveDocument
    if doc is None:
        raise ModelError("no open document")
    doc.SaveAs(path, True)
    return f"exported {path}"


def summary(app) -> dict:
    doc, cd = part(app)
    out = {"name": doc.DisplayName, "features": cd.Features.Count, "bodies": cd.SurfaceBodies.Count}
    if out["bodies"]:
        lo, hi = bounds(cd)
        out["size_mm"] = [round((hi[i] - lo[i]) * 10, 2) for i in range(3)]
        out["box_mm"] = [[round(v * 10, 2) for v in lo], [round(v * 10, 2) for v in hi]]
        try:
            mp = cd.MassProperties
            out["volume_cm3"] = round(mp.Volume, 3)
            out["mass_kg"] = round(mp.Mass, 4)
        except Exception:
            pass
    return out


def mass_props(app) -> dict:
    _, cd = part(app)
    if not has_body(cd):
        raise ModelError("the part has no body")
    mp = cd.MassProperties
    out = {"mass_g": round(mp.Mass * 1000, 1), "volume_cm3": round(mp.Volume, 3)}
    try:
        c = mp.CenterOfMass
        out["cog_mm"] = [round(c.X * 10, 1), round(c.Y * 10, 1), round(c.Z * 10, 1)]
    except Exception:
        pass
    return out


def profile(app) -> dict:
    doc, cd = part(app)
    out = summary(app)
    names, cuts = [], 0
    feats = cd.Features
    for i in range(1, feats.Count + 1):
        f = feats.Item(i)
        names.append(str(f.Name))
        try:
            if int(f.Operation) == 20482:
                cuts += 1
        except Exception:
            pass
    out["features"] = names
    out["cuts"] = cuts
    params = {}
    for group in (cd.Parameters.UserParameters, cd.Parameters.ModelParameters):
        for i in range(1, group.Count + 1):
            prm = group.Item(i)
            try:
                if str(prm.Units) in ("mm", "cm", "m", "in"):
                    params[str(prm.Name)] = round(float(prm.Value) * 10, 3)
            except Exception:
                pass
    out["params"] = params
    return out


def _planar_extreme(cd, axis: int) -> int:
    best, best_no, no = None, 0, 0
    bodies = cd.SurfaceBodies
    for b in range(1, bodies.Count + 1):
        faces = bodies.Item(b).Faces
        for f in range(1, faces.Count + 1):
            no += 1
            try:
                g = faces.Item(f).Geometry
                n, r = g.Normal, g.RootPoint
                comp = (n.X, n.Y, n.Z)[axis]
                at = (r.X, r.Y, r.Z)[axis]
            except Exception:
                continue
            if abs(comp) > 0.99 and (best is None or at > best):
                best, best_no = at, no
    return best_no


def resize_axis(app, p: dict) -> str:
    doc, cd = part(app)
    axis = {"x": 0, "y": 1, "z": 2}.get(str(p.get("axis") or "").lower())
    if axis is None:
        raise ModelError("axis must be x, y or z")
    lo, hi = bounds(cd)
    cur = (hi[axis] - lo[axis]) * 10
    if p.get("value") is not None:
        target = float(p["value"])
    else:
        target = cur + float(p.get("delta") or 0)
    if target <= 0:
        raise ModelError("size must stay above zero")
    name = "xyz"[axis]
    if abs(target - cur) < 0.005:
        return f"{name.upper()} already {target:g} mm"
    for group in (cd.Parameters.ModelParameters, cd.Parameters.UserParameters):
        for i in range(1, group.Count + 1):
            prm = group.Item(i)
            try:
                if str(prm.Units) not in ("mm", "cm") or abs(float(prm.Value) * 10 - cur) > 0.01:
                    continue
            except Exception:
                continue
            try:
                with Transaction(app, doc, f"resize {name}"):
                    old = prm.Expression
                    prm.Expression = expr(round(target, 3))
                    doc.Update()
                    lo, hi = bounds(cd)
                    if abs((hi[axis] - lo[axis]) * 10 - target) > 0.01:
                        prm.Expression = old
                        doc.Update()
                        raise _OtherDimension
            except _OtherDimension:
                continue
            return f"{name.upper()} {cur:g} -> {target:g} mm through {prm.Name}"
    face = _planar_extreme(cd, axis)
    if not face:
        raise ModelError("no dimension drives this direction")
    return pull_face(app, {"face": face, "distance": target - cur})


def describe(info: dict) -> str:
    parts = [f"{info.get('features', 0)} features"]
    if info.get("size_mm"):
        parts.insert(0, "body " + " × ".join(f"{v:g}" for v in info["size_mm"]) + " mm")
    if "volume_cm3" in info:
        parts.append(f"volume {info['volume_cm3']:g} cm³")
    if "mass_kg" in info:
        parts.append(f"mass {info['mass_kg']:g} kg")
    return ", ".join(parts)


def _vec(a, b):
    return (b[0] - a[0], b[1] - a[1], b[2] - a[2])


def _norm(v):
    n = math.sqrt(sum(c * c for c in v)) or 1.0
    return (v[0] / n, v[1] / n, v[2] / n)


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def _rotate(v, k, angle):
    c, s = math.cos(angle), math.sin(angle)
    d = sum(v[i] * k[i] for i in range(3))
    x = _cross(k, v)
    return tuple(v[i] * c + x[i] * s + k[i] * d * (1 - c) for i in range(3))


def _cam(app):
    view = app.ActiveView
    if view is None:
        raise ModelError("no active view")
    return view, view.Camera


def _p(pt):
    return (pt.X, pt.Y, pt.Z)


def set_view(app, name: str) -> str:
    view, cam = _cam(app)
    if name == "fit":
        view.Fit()
        return "whole model in view"
    axes.configure(app)
    views = axes.views()
    if name not in views:
        raise ModelError(f"view '{name}' does not exist")
    direction, up = views[name]
    target = _p(cam.Target)
    dist = math.dist(_p(cam.Eye), target) or 50.0
    d = _norm(direction)
    tg = app.TransientGeometry
    cam.Eye = tg.CreatePoint(target[0] + d[0] * dist, target[1] + d[1] * dist, target[2] + d[2] * dist)
    cam.UpVector = tg.CreateUnitVector(*up)
    cam.Apply()
    view.Fit()
    return f"view {name}"


def move_camera(app, orbit=(0.0, 0.0), pan=(0.0, 0.0), zoom: float = 0.0) -> None:
    view, cam = _cam(app)
    eye, target = _p(cam.Eye), _p(cam.Target)
    up = _norm((cam.UpVector.X, cam.UpVector.Y, cam.UpVector.Z))
    back = _vec(target, eye)
    dist = math.sqrt(sum(c * c for c in back)) or 1.0
    right = _norm(_cross(up, _norm(back)))
    if orbit != (0.0, 0.0):
        back = _rotate(back, up, -orbit[0] * math.pi * 1.6)
        right = _norm(_cross(up, _norm(back)))
        back = _rotate(back, right, -orbit[1] * math.pi * 1.2)
        up = _norm(_cross(_norm(back), right))
    if pan != (0.0, 0.0):
        try:
            w, h = cam.GetExtents()
        except Exception:
            w = h = dist
        shift = tuple(-right[i] * pan[0] * w * 1.5 + up[i] * pan[1] * h * 1.5 for i in range(3))
        target = tuple(target[i] + shift[i] for i in range(3))
    if zoom:
        k = max(0.2, min(5.0, 1.0 - zoom))
        back = tuple(c * k for c in back)
        try:
            w, h = cam.GetExtents()
            cam.SetExtents(w * k, h * k)
        except Exception:
            pass
    tg = app.TransientGeometry
    cam.Target = tg.CreatePoint(*target)
    cam.Eye = tg.CreatePoint(*(target[i] + back[i] for i in range(3)))
    cam.UpVector = tg.CreateUnitVector(*up)
    try:
        cam.ApplyWithoutTransition()
    except Exception:
        cam.Apply()


"""2D drawing of the active part: three views and an isometric, dimensioned and exported to PDF.

Every dimension is attached to view geometry and its value is read back from Inventor
and compared with the model. One that disagrees is deleted and named in the answer, so
the PDF never shows a wrong number. Sheet lengths are centimetres, model lengths millimetres.
"""
from __future__ import annotations

import math
import time
from pathlib import Path
from typing import Any, Optional

from core.inventor import geom, measure
from core.inventor.checks import TOL_MM
from core.inventor.enums import (DRAW_DIM_HORIZONTAL, DRAW_DIM_VERTICAL, DRAWING_DOCUMENT, ISO_STANDARD, LANDSCAPE,
                                 METRIC, SHEET_A3, STYLE_HIDDEN_LINES, STYLE_VISIBLE_ONLY, VIEW_FRONT, VIEW_ISO,
                                 VIEW_RIGHT, VIEW_TOP)
from core.inventor.ops import ModelError, has_body

SCALES = (10.0, 5.0, 2.0, 1.0, 0.5, 0.2, 0.1, 0.05, 0.02, 0.01)
BASE_LEVELS, SIDE_LEVELS = 6, 2
STEP = 0.7
EDGE = 1.5
TITLE_WIDTH, TITLE_HEIGHT = 19.0, 6.5
ISO_WIDTH = 8.0
SHEET_TOL = 1e-3
VIEW_TIMEOUT = 40.0


def scale_text(s: float) -> str:
    return f"{s:g}:1" if s >= 1 else f"1:{1 / s:g}"


def pick_scale(need) -> float:
    """Largest standard scale for which need(scale) says the views fit."""
    for s in SCALES:
        if need(s):
            return s
    raise ModelError("the part is too large for an A3 drawing")


def _closed_end(face, edge) -> bool:
    """True when the hole ends here: the neighbouring face lies inside the hole's own circle."""
    return any(all(e.radius is not None and e.radius <= edge.radius + TOL_MM for e in f.edges)
               for f in edge.faces if f is not face)


def _thread(k, face) -> dict:
    """Designation, class and depth of the thread in a hole wall; empty when it is plain."""
    try:
        feat = k.feature(face.feature)
        if feat.Tapped:
            return measure.thread_data(feat)
    except Exception:
        pass
    try:
        infos = face.obj.ThreadInfos
        if infos is not None and infos.Count > 0:
            ti = infos.Item(1)
            return {"ThreadDesignation": ti.ThreadDesignation, "Class": ti.Class}
    except Exception:
        pass
    return {}


def cylinders(k, topo) -> list[dict]:
    """Every full cylinder of the part along a model axis, with the text its dimension gets."""
    out: dict = {}
    for f in topo.faces:
        rims = [e for e in f.edges if e.type == "circle"]
        if f.type != "cylinder" or not rims:
            continue
        axis = next((i for i, a in enumerate(geom.AXES.values()) if geom.parallel(f.axis, a, 0.05)), None)
        if axis is None:
            continue
        d = 2 * f.radius
        text = f"Ø{round(d, 2):g}"
        if f.concave:
            depth = measure.hole_data(f)["depth_mm"]
            blind = any(_closed_end(f, e) for e in rims)
            t = _thread(k, f)
            if t:
                text = " - ".join(str(v) for v in (t.get("ThreadDesignation"), t.get("Class")) if v)
                if t.get("ThreadDepth"):
                    text += f", navoj {round(t['ThreadDepth'], 2):g}"
            if blind and depth is not None:
                text += f", dubina {round(depth, 2):g}"
            elif len(rims) == 2:
                text += ", kroz"
        c = rims[0].center
        key = (axis, round(d, 3), text, tuple(round(c[i], 3) for i in range(3) if i != axis))
        out.setdefault(key, {"axis": axis, "diameter": d, "text": text, "center": c})
    return list(out.values())


class View:
    """A drawing view and which model axis runs across, up and into the sheet."""

    levels = BASE_LEVELS

    def __init__(self, tg, obj, box: dict):
        self.tg, self.obj, self.box = tg, obj, box
        o = self.at((0, 0, 0))
        self.h = self.v = self.depth = None
        for i in range(3):
            q = self.at(tuple(100.0 if j == i else 0.0 for j in range(3)))
            dx, dy = abs(q[0] - o[0]), abs(q[1] - o[1])
            if max(dx, dy) < SHEET_TOL:
                self.depth = i
            elif dx > dy:
                self.h = i
            else:
                self.v = i
        if None in (self.h, self.v, self.depth):
            raise ModelError("Inventor returned a view that is not square to the part")

    def at(self, p) -> tuple[float, float]:
        q = self.obj.ModelToSheetSpace(self.tg.CreatePoint(*(c / 10 for c in p)))
        return q.X, q.Y

    def limits(self) -> tuple[float, float, float, float]:
        a, b = self.at(self.box["min"]), self.at(self.box["max"])
        return min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1])

    def read_curves(self) -> None:
        """Lines as their two ends, circles and arcs also as centre and radius on the sheet."""
        self.lines, self.circles, self.points = [], [], []
        curves = self.obj.DrawingCurves
        for i in range(1, curves.Count + 1):
            c = curves.Item(i)
            s, e, m = c.StartPoint, c.EndPoint, c.CenterPoint
            ends = [(p.X, p.Y) for p in (s, e) if p is not None]
            self.points += [(p, c) for p in ends]
            if m is None:
                if len(ends) == 2:
                    self.lines.append((ends[0], ends[1], c))
                continue
            mid = (m.X, m.Y)
            if ends:
                r = math.dist(mid, ends[0])
            else:
                try:
                    r = c.ModelGeometry.Geometry.Radius * self.obj.Scale
                except Exception:
                    continue
                self.circles.append((mid, r, c))
            self.points += [((mid[0] + dx * r, mid[1] + dy * r), c) for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1))]

    def circle(self, center, diameter: float):
        want, r = self.at(center), diameter / 20 * self.obj.Scale
        for mid, got, curve in self.circles:
            if math.dist(mid, want) < SHEET_TOL and abs(got - r) < SHEET_TOL:
                return curve
        return None

    def extreme(self, i: int, value: float):
        """A point of the outline that lies on the given sheet coordinate."""
        return next(((p, c) for p, c in self.points if abs(p[i] - value) < SHEET_TOL), None)


class Sheet:
    def __init__(self, app, sheet, center_intent: int):
        self.tg, self.sheet, self.center_intent = app.TransientGeometry, sheet, center_intent
        self.dims = sheet.DrawingDimensions.GeneralDimensions
        self.count = 0
        self.missing: list[str] = []

    def point(self, x: float, y: float):
        return self.tg.CreatePoint2d(x, y)

    def on(self, curve, p):
        return self.sheet.CreateGeometryIntent(curve, self.point(*p))

    def center(self, curve):
        return self.sheet.CreateGeometryIntent(curve, self.center_intent)

    def add(self, what: str, want: float, make) -> bool:
        """Create a dimension and keep it only if Inventor measures the model's own value."""
        try:
            dim = make()
        except Exception as e:
            self.missing.append(f"{what} ({_reason(e)})")
            return False
        got = float(dim.ModelValue) * 10.0
        if abs(got - want) > TOL_MM:
            dim.Delete()
            self.missing.append(f"{what} (Inventor measured {got:g} instead of {want:g})")
            return False
        self.count += 1
        return True


def _reason(e: Exception) -> str:
    args = getattr(e, "args", ())
    if len(args) >= 3 and isinstance(args[2], tuple) and len(args[2]) > 2 and args[2][2]:
        return str(args[2][2]).strip()
    return str(e) or type(e).__name__


def _center_intent(app) -> int:
    from core.inventor import dispatch

    return dispatch.enum_value(app, "PointIntentEnum", "kCenterPointIntent")


def _wait(views, sleep=time.sleep, clock=time.monotonic) -> None:
    """Views are computed in the background; their curves are complete only afterwards."""
    end = clock() + VIEW_TIMEOUT
    while not all(v.IsUpdateComplete for v in views):
        if clock() >= end:
            raise ModelError("Inventor did not finish computing the drawing views")
        sleep(0.2)


def _base_view(app, sheet, part, box: dict, cyls: list[dict]) -> View:
    """The view that looks along most hole axes, or along the thinnest side when there are none."""
    size = box["size"]
    face_on = max(range(3), key=lambda i: (sum(c["axis"] == i for c in cyls), -size[i]))
    middle = app.TransientGeometry.CreatePoint2d(sheet.Width / 2, sheet.Height / 2)
    for side in (VIEW_FRONT, VIEW_TOP, VIEW_RIGHT):
        obj = sheet.DrawingViews.AddBaseView(part, middle, 1.0, side, STYLE_HIDDEN_LINES)
        view = View(app.TransientGeometry, obj, box)
        if view.depth == face_on:
            return view
        obj.Delete()
    raise ModelError("no standard view faces the part")


def _low(levels: int) -> float:
    return STEP * (levels + 1) + 0.6


def _high(cyls: list[dict], axis: int) -> float:
    return STEP * min(BASE_LEVELS, len({c["text"] for c in cyls if c["axis"] == axis})) + 0.6


def _place(app, sheet, part, base: View, cyls: list[dict]) -> tuple[list[View], float]:
    """Base view at the upper left, one projected to its right, one below it, and an isometric."""
    size, tg = base.box["size"], app.TransientGeometry
    w, h, d = (size[i] / 10 for i in (base.h, base.v, base.depth))
    low, side = _low(BASE_LEVELS), _low(SIDE_LEVELS)
    top = max(_high(cyls, base.depth), _high(cyls, base.h))
    between = low + _high(cyls, base.v)

    def fits(q: float) -> bool:
        clear = EDGE + low + w * q <= sheet.Width - TITLE_WIDTH - EDGE
        floor = EDGE if clear else TITLE_HEIGHT
        return (2 * EDGE + low + side + (w + d) * q + ISO_WIDTH <= sheet.Width
                and EDGE + top + between + side + (h + d) * q + floor <= sheet.Height)

    s = pick_scale(fits)
    x, y = EDGE + low + w * s / 2, sheet.Height - EDGE - top - h * s / 2
    right, down = x + w * s / 2 + side + d * s / 2, y - h * s / 2 - between - d * s / 2
    base.obj.Scale = s
    base.obj.Position = tg.CreatePoint2d(x, y)
    add = sheet.DrawingViews.AddProjectedView
    objs = [add(base.obj, tg.CreatePoint2d(right, y), STYLE_HIDDEN_LINES),
            add(base.obj, tg.CreatePoint2d(x, down), STYLE_HIDDEN_LINES)]
    diagonal = geom.norm(size) / 10
    small = next((q for q in SCALES if q <= s and diagonal * q <= ISO_WIDTH), SCALES[-1])
    corner = tg.CreatePoint2d(sheet.Width - EDGE - ISO_WIDTH / 2, sheet.Height - EDGE - ISO_WIDTH / 2)
    iso = sheet.DrawingViews.AddBaseView(part, corner, small, VIEW_ISO, STYLE_VISIBLE_ONLY)
    for v in (base.obj, *objs):
        v.DisplayTangentEdges = False
    _wait((base.obj, *objs, iso))
    views = [base] + [View(tg, v, base.box) for v in objs]
    for v in views[1:]:
        v.levels = SIDE_LEVELS
    return views, s


def _levels(view: View, i: int, cyls: list[dict]) -> list[tuple[int, float, str, Any, Optional[tuple]]]:
    """(rank, sheet coordinate, kind, curve, point) of everything worth locating along sheet direction i."""
    out = []
    for c in cyls:
        if c["axis"] == view.depth:
            curve = view.circle(c["center"], c["diameter"])
            if curve is not None:
                out.append((0, view.at(c["center"])[i], "centre", curve, None))
    for a, b, curve in view.lines:
        if abs(a[i] - b[i]) < SHEET_TOL and abs(a[1 - i] - b[1 - i]) > SHEET_TOL:
            out.append((1, a[i], "edge", curve, a))
    return out


def _linear(sheet: Sheet, view: View, i: int, cyls: list[dict], done: set) -> None:
    """Overall size and distances from the left or lower side, each model coordinate once per drawing."""
    axis = view.h if i == 0 else view.v
    name, box = "XYZ"[axis], view.box
    lim = view.limits()
    lo, hi = lim[i], lim[i + 2]
    scale = view.obj.Scale
    kind = DRAW_DIM_HORIZONTAL if i == 0 else DRAW_DIM_VERTICAL
    start = view.extreme(i, lo)
    if start is None:
        if (axis, "all") not in done:
            sheet.missing.append(f"{name} direction (no straight or round outline to measure from)")
            done.add((axis, "all"))
        return

    def dim(what: str, at: float, intent, row: int) -> bool:
        off = lim[1 - i] - STEP * (row + 1)
        text = sheet.point((lo + at) / 2, off) if i == 0 else sheet.point(off, (lo + at) / 2)
        return sheet.add(what, (at - lo) / scale * 10,
                         lambda: sheet.dims.AddLinear(text, sheet.on(start[1], start[0]), intent(), kind))

    flipped = view.at(box["min"])[i] > view.at(box["max"])[i]
    row, left_out = 0, 0
    for _, at, what, curve, p in sorted(_levels(view, i, cyls), key=lambda t: (t[0], t[1])):
        from_min = (hi - at if flipped else at - lo) / scale * 10
        key = (axis, round(from_min, 2))
        if key in done or min(at - lo, hi - at) < SHEET_TOL:
            continue
        done.add(key)
        if row >= view.levels:
            left_out += 1
            continue
        intent = (lambda c=curve: sheet.center(c)) if p is None else (lambda c=curve, q=p: sheet.on(c, q))
        row += dim(f"{what} at {name} {from_min:g}", at, intent, row)
    if left_out:
        sheet.missing.append(f"{left_out} more positions along {name} (no room)")
    if (axis, "all") not in done:
        end = view.extreme(i, hi)
        if end is None:
            sheet.missing.append(f"overall {name}")
        else:
            dim(f"overall {name}", hi, lambda: sheet.on(end[1], end[0]), row)
        done.add((axis, "all"))


def _diameters(sheet: Sheet, view: View, cyls: list[dict]) -> None:
    """One label per kind of hole, with how many there are."""
    groups: dict = {}
    for c in cyls:
        if c["axis"] == view.depth:
            groups.setdefault((c["text"], round(c["diameter"], 3)), []).append(c)
    top = view.limits()[3]
    found = []
    for (text, d), same in groups.items():
        hit = next(((c, q) for c in same if (q := view.circle(c["center"], c["diameter"])) is not None), None)
        if hit is None:
            sheet.missing.append(f"{text} (its circle is not in the view)")
        else:
            found.append((view.at(hit[0]["center"])[0], f"{len(same)}x {text}" if len(same) > 1 else text, d, hit[1]))
    for row, (x, text, d, curve) in enumerate(sorted(found, key=lambda t: -t[0])):
        if row >= BASE_LEVELS:
            sheet.missing.append(f"{text} (no room)")
            continue

        def make():
            dim = sheet.dims.AddDiameter(sheet.point(x + 1.0, top + 0.6 + STEP * row),
                                         sheet.sheet.CreateGeometryIntent(curve))
            dim.HideValue = True
            dim.Text.Text = text
            return dim

        sheet.add(text, d, make)


def _new_drawing(app):
    template = app.FileManager.GetTemplateFile(DRAWING_DOCUMENT, METRIC, ISO_STANDARD)
    return app.Documents.Add(DRAWING_DOCUMENT, template, True)


def make(k, path: str) -> dict:
    """Draw the kernel's part and write the PDF; the part is untouched and active again afterwards."""
    app, part = k.app, k.doc
    if not has_body(k.cd):
        raise ModelError("open a part with a body first")
    target = Path(path)
    if target.suffix.lower() != ".pdf":
        target = target.with_name(target.name + ".pdf")
    if target.exists():
        raise ModelError(f"{target} already exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    box = measure.body_box(k.cd)
    cyls = cylinders(k, k.topo())
    center = _center_intent(app)
    doc = _new_drawing(app)
    try:
        page = doc.ActiveSheet
        page.Size = SHEET_A3
        page.Orientation = LANDSCAPE
        views, scale = _place(app, page, part, _base_view(app, page, part, box, cyls), cyls)
        sheet = Sheet(app, page, center)
        done: set = set()
        for v in views:
            v.read_curves()
        for v in views:
            _diameters(sheet, v, cyls)
            _linear(sheet, v, 0, cyls, done)
            _linear(sheet, v, 1, cyls, done)
        if not sheet.count:
            raise ModelError("no dimension could be placed: " + "; ".join(sheet.missing[:3]))
        doc.Update()
        doc.SaveAs(str(target), True)
    finally:
        try:
            doc.Close(True)
        finally:
            part.Activate()
    if not target.exists() or not target.stat().st_size:
        raise ModelError("Inventor did not write the PDF")
    return {"path": str(target), "scale": scale_text(scale), "dimensions": sheet.count, "missing": sheet.missing}

"""Threaded holes by voice and the dimensioned PDF drawing, on fake Inventor objects."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.inventor import drawing, enums, kernel
from core.inventor.com import ComWorker
from core.inventor.ops import ModelError
from core.inventor.service import InventorService
from tests.test_inventor import Coll, Geometry, P

SIZE = (60.0, 40.0, 10.0)
CENTER = 57000
FACING = {enums.VIEW_FRONT: (0, 2, 1), enums.VIEW_TOP: (0, 1, 2), enums.VIEW_RIGHT: (1, 2, 0),
          enums.VIEW_ISO: (0, 1, 2)}


def cyl(x, y, d, text, axis=2):
    return {"axis": axis, "diameter": d, "text": text, "center": (x, y, SIZE[2])}


class Curve:
    def __init__(self, start=None, end=None, center=None, radius=None):
        self.StartPoint, self.EndPoint = (None if p is None else P(*p) for p in (start, end))
        self.CenterPoint = None if center is None else P(*center)
        self.ModelGeometry = NS(Geometry=NS(Radius=radius))


class FakeView:
    """Projects a 60 x 40 x 10 plate and its holes the way Inventor would, centred on Position."""

    IsUpdateComplete = True

    def __init__(self, page, position, scale, axes):
        self.page, self.Position, self.Scale, self.axes = page, position, scale, axes
        self.deleted = False

    def ModelToSheetSpace(self, p):
        q = (p.X, p.Y, p.Z)
        h, v, _ = self.axes
        return P(self.Position.X + (q[h] - SIZE[h] / 20) * self.Scale,
                 self.Position.Y + (q[v] - SIZE[v] / 20) * self.Scale)

    def _sheet(self, h, v):
        p = [0.0, 0.0, 0.0]
        p[self.axes[0]], p[self.axes[1]] = h / 10, v / 10
        q = self.ModelToSheetSpace(P(*p))
        return q.X, q.Y

    @property
    def DrawingCurves(self):
        w, t = SIZE[self.axes[0]], SIZE[self.axes[1]]
        c = [self._sheet(*q) for q in ((0, 0), (w, 0), (w, t), (0, t))]
        out = Coll(Curve(c[i], c[(i + 1) % 4]) for i in range(4))
        for h in self.page.holes:
            if h["axis"] == self.axes[2]:
                out.append(Curve(center=self._sheet(h["center"][self.axes[0]], h["center"][self.axes[1]]),
                                 radius=h["diameter"] / 20))
        return out

    def Delete(self):
        self.deleted = True


class Page:
    Width, Height = 42.0, 29.7

    def __init__(self, holes, skew=0.0):
        self.holes, self.skew, self.views, self.linear, self.round = holes, skew, [], [], []
        self.DrawingViews = NS(AddBaseView=self._base, AddProjectedView=self._projected)
        self.DrawingDimensions = NS(GeneralDimensions=NS(AddLinear=self._linear, AddDiameter=self._diameter))

    def _base(self, part, at, scale, side, style):
        self.views.append(FakeView(self, at, scale, FACING[side]))
        return self.views[-1]

    def _projected(self, parent, at, style):
        h, v, d = parent.axes
        axes = (d, v, h) if abs(at.X - parent.Position.X) > 1e-6 else (h, d, v)
        self.views.append(FakeView(self, at, parent.Scale, axes))
        return self.views[-1]

    def CreateGeometryIntent(self, curve, intent=None):
        if intent is None:
            return curve
        return curve.CenterPoint if intent == CENTER else intent

    def _scale(self):
        return next(v.Scale for v in self.views if not v.deleted)

    def _linear(self, text, a, b, kind):
        apart = abs(a.X - b.X) if kind == enums.DRAW_DIM_HORIZONTAL else abs(a.Y - b.Y)
        dim = NS(ModelValue=apart / self._scale() + self.skew, kind=kind, text=text, deleted=False)
        dim.Delete = lambda: setattr(dim, "deleted", True)
        self.linear.append(dim)
        return dim

    def _diameter(self, text, curve):
        dim = NS(ModelValue=curve.ModelGeometry.Geometry.Radius * 2, Text=NS(Text=""), HideValue=False, at=text)
        self.round.append(dim)
        return dim


class Rig:
    def __init__(self, monkeypatch, holes, skew=0.0, writes=True):
        self.log, self.page = [], Page(holes, skew)
        rig = self

        class Doc:
            ActiveSheet = self.page
            Update = staticmethod(lambda: None)

            def SaveAs(self, path, copy):
                rig.log.append(("save", copy))
                if writes:
                    Path(path).write_bytes(b"%PDF")

            def Close(self, skip):
                rig.log.append(("close", skip))

        app = NS(TransientGeometry=Geometry(),
                 FileManager=NS(GetTemplateFile=lambda *a: rig.log.append(("template",) + a) or "iso.idw"),
                 Documents=NS(Add=lambda *a: Doc()))
        part = NS(Activate=lambda: rig.log.append(("part active",)), DisplayName="Deo1.ipt")
        self.k = NS(app=app, doc=part, cd=NS(SurfaceBodies=NS(Count=1)), topo=lambda: None)
        monkeypatch.setattr(drawing, "_center_intent", lambda app: CENTER)
        monkeypatch.setattr(drawing, "cylinders", lambda k, topo: holes)
        monkeypatch.setattr(drawing.measure, "body_box", lambda cd: {"min": (0.0, 0.0, 0.0), "max": SIZE, "size": SIZE})


HOLES = [cyl(10, 10, 5.0, "M6x1 - 6H, dubina 8"), cyl(50, 10, 5.0, "M6x1 - 6H, dubina 8"), cyl(30, 25, 8.0, "Ø8, kroz")]


def values(page, kind):
    return sorted(round(d.ModelValue * 10, 3) for d in page.linear if d.kind == kind and not d.deleted)


def test_drawing_dimensions_overall_size_and_every_hole_once(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, HOLES)
    done = drawing.make(rig.k, str(tmp_path / "deo.pdf"))
    assert (tmp_path / "deo.pdf").exists() and done["missing"] == []
    flat = values(rig.page, enums.DRAW_DIM_HORIZONTAL) + values(rig.page, enums.DRAW_DIM_VERTICAL)
    assert sorted(flat) == [10, 10, 10, 25, 30, 40, 50, 60]
    assert sorted(d.Text.Text for d in rig.page.round) == ["2x M6x1 - 6H, dubina 8", "Ø8, kroz"]
    assert all(d.HideValue for d in rig.page.round) and done["dimensions"] == 10
    assert ("template", enums.DRAWING_DOCUMENT, enums.METRIC, enums.ISO_STANDARD) in rig.log
    assert rig.log[-3:] == [("save", True), ("close", True), ("part active",)]


def test_everything_stays_on_the_sheet(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, HOLES)
    drawing.make(rig.k, str(tmp_path / "deo.pdf"))
    page = rig.page
    spots = [d.text for d in page.linear] + [d.at for d in page.round]
    live = [v for v in page.views if not v.deleted]
    for v in live:
        w, h = SIZE[v.axes[0]] / 10 * v.Scale, SIZE[v.axes[1]] / 10 * v.Scale
        spots += [P(v.Position.X - w / 2, v.Position.Y - h / 2), P(v.Position.X + w / 2, v.Position.Y + h / 2)]
    assert len(live) == 4
    assert all(1 < p.X < page.Width - 1 and 1 < p.Y < page.Height - 1 for p in spots)


def test_a_wrong_value_never_reaches_the_pdf(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, HOLES, skew=0.05)
    done = drawing.make(rig.k, str(tmp_path / "deo.pdf"))
    assert all(d.deleted for d in rig.page.linear) and done["dimensions"] == 2
    assert any("overall X (Inventor measured 60.5 instead of 60)" == m for m in done["missing"])


def test_failure_closes_the_drawing_and_returns_to_the_part(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, HOLES, writes=False)
    with pytest.raises(ModelError, match="did not write the PDF"):
        drawing.make(rig.k, str(tmp_path / "deo.pdf"))
    assert rig.log[-2:] == [("close", True), ("part active",)]


def test_too_many_positions_are_reported_not_hidden(monkeypatch, tmp_path):
    rig = Rig(monkeypatch, [cyl(4 + 5 * i, 10, 3.0, "Ø3, kroz") for i in range(9)])
    done = drawing.make(rig.k, str(tmp_path / "deo.pdf"))
    assert "3 more positions along X (no room)" in done["missing"]


def ring(center, r, *faces):
    return NS(type="circle", radius=r, center=center, faces=list(faces))


def wall(r, z0, z1, floor_edges, tapped=None):
    """A hole along Z whose lower end meets a face with the given edges."""
    f = NS(id="f1", type="cylinder", radius=r, concave=True, axis=(0, 0, 1), origin=(5, 5, 0), feature="Hole1",
           obj=NS(ThreadInfos=tapped))
    lid = NS(edges=[NS(radius=None)])
    floor = NS(edges=[])
    top, low = ring((5, 5, z1), r, f, lid), ring((5, 5, z0), r, f, floor)
    floor.edges = [low] + floor_edges
    f.edges = [top, low]
    return NS(faces=[f])


def no_feature(name):
    raise ModelError("none")


def test_labels_tell_blind_through_and_threaded_holes_apart():
    k = NS(feature=no_feature)
    m6 = Coll([NS(ThreadDesignation="M6x1", Class="6H")])
    text = lambda topo: [c["text"] for c in drawing.cylinders(k, topo)]
    assert text(wall(4, 2, 10, [])) == ["Ø8, dubina 8"]
    assert text(wall(4, 0, 10, [NS(radius=None)])) == ["Ø8, kroz"]
    assert text(wall(4, 4, 10, [NS(radius=7)])) == ["Ø8, kroz"]
    assert text(wall(2.5, 0, 10, [NS(radius=None)], m6)) == ["M6x1 - 6H, kroz"]


def test_label_carries_the_thread_depth(monkeypatch):
    monkeypatch.setattr(drawing.measure, "thread_data",
                        lambda f: {"ThreadDesignation": "M8x1.25", "Class": "6H", "ThreadDepth": 12.0})
    k = NS(feature=lambda name: NS(Tapped=True))
    assert drawing.cylinders(k, wall(3.4, 0, 16, []))[0]["text"] == "M8x1.25 - 6H, navoj 12, dubina 16"


def test_scale_is_the_largest_standard_one_that_fits():
    assert drawing.pick_scale(lambda s: 6 * s <= 20) == 2 and drawing.scale_text(2.0) == "2:1"
    assert drawing.pick_scale(lambda s: 100 * s <= 21) == 0.2 and drawing.scale_text(0.2) == "1:5"
    with pytest.raises(ModelError):
        drawing.pick_scale(lambda s: False)


class ThreadService:
    def __init__(self, monkeypatch, ok=True):
        from tests.test_inventor import Model

        self.app, self.calls = Model(), []
        rig = self

        def run(action, p):
            rig.calls.append((action, p))
            if not ok:
                return {"ok": False, "message": "Not done: Inventor has no thread M6x3."}
            rig.app.features.append("tap")
            return {"ok": True, "data": {"thread": [{"ThreadDesignation": "M6x1", "Class": "6H"}]}}

        monkeypatch.setattr(kernel, "for_app", lambda app: NS(run=run, doc=NS(DisplayName="Deo1.ipt")))
        self.svc = InventorService(ComWorker(connect=lambda launch: self.app))
        self.svc.run("extrude", {"shape": "rectangle", "width": "60", "depth": "40", "distance": "20"})


def test_voice_thread_becomes_a_tapped_hole_from_the_top(monkeypatch):
    rig = ThreadService(monkeypatch)
    out = rig.svc.run("hole", {"thread": "M6", "x": "10", "y": "5", "depth": "12"})
    action, p = rig.calls[0]
    assert action == "feature" and p["type"] == "hole" and p["depth"] == "12"
    assert p["positions"] == [{"at": [10.0, 5.0, 20.0]}] and p["face"]["side"] == "top"
    assert p["thread"] == {"size": "M6", "pitch": "coarse", "depth": "full"}
    assert out.startswith("Done: threaded hole M6x1 6H at 10, 5 mm")


def test_refused_thread_is_spoken_once(monkeypatch):
    out = ThreadService(monkeypatch, ok=False).svc.run("hole", {"thread": "M6", "pitch": "3"})
    assert out == "Not done: Inventor has no thread M6x3."


def test_voice_drawing_says_what_is_missing(monkeypatch, tmp_path):
    rig = ThreadService(monkeypatch)
    monkeypatch.setattr(drawing, "make", lambda k, path: {"path": path, "scale": "1:1", "dimensions": 7,
                                                          "missing": ["overall Y"]})
    out = rig.svc.run("drawing", {"path": str(tmp_path / "a.pdf")})
    assert "scale 1:1, 7 dimensions. Not dimensioned: overall Y." in out


def test_plugin_offers_threads_and_drawing():
    from plugins.inventor import PLUGIN

    props = PLUGIN["parameters"]["properties"]
    assert "drawing" in props["action"]["enum"] and {"thread", "pitch", "thread_depth"} <= set(props)

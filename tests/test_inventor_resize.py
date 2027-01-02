import math
from types import SimpleNamespace as NS

import pytest

from core.inventor import features_shapes, measure, ops
from core.inventor.checks import Report
from core.inventor.com import ComWorker
from core.inventor.service import InventorService
from tests.test_inventor import Coll, Model


class Parameter:
    Units = "mm"

    def __init__(self, app, name, axes, mm):
        self.app, self.Name, self.axes, self._mm = app, name, axes, mm

    @property
    def Value(self):
        return self._mm / 10

    @property
    def Expression(self):
        return f"{self._mm:g} mm"

    @Expression.setter
    def Expression(self, text):
        self._mm = float(text.split()[0])
        lo, hi = self.app.body
        self.app.body = lo, tuple(lo[i] + self._mm / 10 if i in self.axes else hi[i] for i in range(3))


@pytest.fixture
def cube():
    app = Model()
    svc = InventorService(ComWorker(connect=lambda launch: app))
    svc.run("extrude", {"shape": "rectangle", "width": "50", "depth": "50", "distance": "50"})
    doc = app.ActiveDocument
    doc.Update = lambda: None
    doc.ComponentDefinition.Parameters = NS(ModelParameters=Coll([Parameter(app, "d0", (2,), 50.0)]),
                                            UserParameters=Coll())
    return app, svc


def _size(app):
    lo, hi = app.body
    return [round((b - a) * 10, 3) for a, b in zip(lo, hi)]


def test_resize_skips_a_dimension_that_drives_another_axis(cube):
    app, _ = cube
    app.ActiveDocument.ComponentDefinition.Parameters.ModelParameters.append(Parameter(app, "d1", (0,), 50.0))
    assert ops.resize_axis(app, {"axis": "x", "value": 80}) == "X 50 -> 80 mm through d1"
    assert _size(app) == [80, 50, 50] and ("tx", "abort") in app.log


def test_resize_moves_the_face_when_no_dimension_drives_the_axis(cube, monkeypatch):
    app, _ = cube
    monkeypatch.setattr(ops, "_planar_extreme", lambda cd, axis: 7)
    monkeypatch.setattr(ops, "pull_face", lambda app, p: p)
    assert ops.resize_axis(app, {"axis": "x", "value": 80}) == {"face": 7, "distance": 30}
    assert _size(app) == [50, 50, 50]


def test_resize_of_a_round_body_may_move_two_axes(cube):
    app, _ = cube
    app.ActiveDocument.ComponentDefinition.Parameters.ModelParameters[0].axes = (0, 1)
    assert "through d0" in ops.resize_axis(app, {"axis": "x", "value": 80})
    assert _size(app) == [80, 80, 50]


def test_resize_through_a_dimension_is_reported_as_done(cube):
    app, svc = cube
    said = svc.run("resize", {"axis": "z", "value": 80})
    assert said.startswith("Done: Z 50 -> 80 mm through d0") and _size(app) == [50, 50, 80]


@pytest.mark.parametrize("operation, place, direction", [
    ("cut", {"plane": "top"}, ops.NEGATIVE), ("cut", {"on": "top"}, ops.NEGATIVE), ("cut", {}, ops.NEGATIVE),
    ("cut", {"plane": "back"}, ops.NEGATIVE), ("cut", {"plane": "right"}, ops.NEGATIVE),
    ("cut", {"plane": "bottom"}, ops.POSITIVE), ("cut", {"plane": "left"}, ops.POSITIVE),
    ("join", {"on": "top"}, ops.POSITIVE), ("join", {"plane": "right"}, ops.POSITIVE), ("join", {}, ops.POSITIVE),
    ("join", {"on": "bottom"}, ops.NEGATIVE), ("join", {"plane": "front"}, ops.NEGATIVE),
    ("join", {"plane": "left"}, ops.NEGATIVE), ("cut", {"plane": "top", "direction": "up"}, ops.POSITIVE),
])
def test_cuts_go_into_the_body_and_bosses_out_of_it(cube, operation, place, direction):
    app, svc = cube
    svc.run("extrude", {"shape": "circle", "diameter": 8, "distance": 5, "operation": operation, **place})
    assert [x for x in app.log if x[0] == "extrude"][-1][3] == ("5 mm", direction)


def test_a_hole_on_the_top_plane_goes_down(cube):
    app, svc = cube
    svc.run("hole", {"diameter": 8, "plane": "top"})
    assert [x for x in app.log if x[0] == "extrude"][-1][3] == ("through", ops.NEGATIVE)


def test_the_first_body_still_grows_up():
    app = Model()
    ops.extrude(app, "rectangle", {"width": 10, "depth": 10, "distance": 5, "plane": "bottom"})
    assert app.log[1][3] == ("5 mm", ops.POSITIVE)


def _bore(bottom):
    bore = NS(edges=[])
    plate = NS(edges=[NS(radius=None)])
    mouth = NS(radius=4.0, faces=[bore, plate])
    end = NS(radius=4.0, faces=[bore, bottom])
    plate.edges.append(mouth)
    bottom.edges.append(end)
    bore.edges += [mouth, end]
    return bore


def test_a_closed_bore_is_not_through():
    assert measure._through(_bore(NS(edges=[])), 10.0) is False
    assert measure._through(_bore(NS(edges=[NS(radius=None)])), 10.0) is True
    assert measure._through(_bore(NS(edges=[])), None) is None


@pytest.mark.parametrize("angle", [60.0, 90.0, 120.0, 180.0, 270.0, 300.0])
@pytest.mark.parametrize("built, ok", [(0.0, True), (7.0, False)])
def test_partial_revolve_is_checked_by_its_end_faces(monkeypatch, angle, built, ok):
    t = math.radians(angle + built)
    caps = [NS(feature="r", type="plane", normal=(0.0, -1.0, 0.0)),
            NS(feature="r", type="plane", normal=(-math.sin(t), math.cos(t), 0.0))]
    volumes = iter([0.0, 2 * math.pi * 10 * 4 * angle / 360])
    monkeypatch.setattr(features_shapes, "operation", lambda k, p: ("new_body", 0))
    monkeypatch.setattr(features_shapes, "_axis_obj", lambda *a: None)
    monkeypatch.setattr(features_shapes.work, "axis_line", lambda k, a: ((0, 0, 0), (0.0, 0.0, 1.0)))
    monkeypatch.setattr(features_shapes, "_profile_area_centroid", lambda *a: (4.0, (10.0, 0.0, 0.0)))
    monkeypatch.setattr(features_shapes, "volume", lambda k: next(volumes))
    monkeypatch.setattr(features_shapes, "finish", lambda *a: "r")
    k = NS(session=lambda s: NS(profile=lambda p: None), topo=lambda: NS(faces=caps),
           cd=NS(Features=NS(RevolveFeatures=NS(AddByAngle=lambda *a: None))))
    rep = Report()
    features_shapes.revolve(k, {"axis": "z", "angle": angle}, rep)
    assert all(c.ok for c in rep.checks) is ok


@pytest.mark.parametrize("operation, keep, before, after, ok", [
    ("join", True, [100.0, 40.0], [130.0, 40.0], True),
    ("join", True, [100.0, 40.0], [100.0, 40.0, 40.0], False),
    ("join", False, [100.0, 40.0, 500.0], [130.0, 500.0], True),
    ("join", False, [100.0, 40.0, 500.0], [60.0, 500.0], False),
    ("intersect", False, [100.0, 40.0, 500.0], [10.0, 500.0], True),
    ("intersect", True, [100.0, 40.0], [10.0, 40.0], True),
    ("intersect", False, [100.0, 40.0, 500.0], [500.0], False),
    ("intersect", False, [100.0, 40.0], [60.0], False),
    ("cut", True, [100.0, 40.0, 500.0], [90.0, 40.0, 500.0], True),
])
def test_combine_counts_the_bodies_that_stay(monkeypatch, operation, keep, before, after, ok):
    lists = iter([before, after])
    monkeypatch.setattr(features_shapes.measure, "solids", lambda cd: next(lists))
    monkeypatch.setattr(features_shapes.measure, "body_volume", lambda b: b)
    monkeypatch.setattr(features_shapes, "finish", lambda *a: "c")
    k = NS(app=NS(TransientObjects=NS(CreateObjectCollection=lambda: NS(Add=lambda b: None))),
           cd=NS(Features=NS(CombineFeatures=NS(Add=lambda *a: None))))
    rep = Report()
    features_shapes.combine(k, {"base": 1, "tools": [2], "operation": operation, "keep_tools": keep}, rep)
    assert all(c.ok for c in rep.checks) is ok

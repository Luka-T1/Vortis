import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.inventor import checks, geom, kernel, measure, refs, threads
from core.inventor.ops import ModelError


def test_compare_uses_tolerance_and_reports_error():
    ok = checks.compare("x", 10.0, 10.004)
    bad = checks.compare("x", 10.0, 10.02)
    assert ok.ok and abs(ok.error - 0.004) < 1e-9
    assert not bad.ok and "FAILED" in bad.text()


def test_compare_lists_and_missing_measurement():
    assert checks.compare("p", [1, 2, 3], [1, 2, 3.005]).ok
    assert not checks.compare("p", [1, 2, 3], [1, 2]).ok
    assert not checks.compare("p", 5.0, None).ok


def test_report_require_raises_with_failed_checks():
    rep = checks.Report()
    rep.compare("a", 1.0, 1.0)
    rep.add(checks.flag("health", False, "driver_lost"))
    with pytest.raises(checks.CheckFailed) as e:
        rep.require()
    assert len(e.value.checks) == 1 and "driver_lost" in str(e.value)


def test_geom_helpers():
    assert geom.parallel((0, 0, 1), (0, 0, -2))
    assert abs(geom.angle_between((1, 0, 0), (0, 1, 0)) - 90) < 1e-9
    assert abs(geom.point_line_distance((3, 4, 0), (0, 0, 0), (1, 0, 0)) - 4) < 1e-12


def test_threads_designation_and_limits():
    assert threads.designation("M6") == (6, 1.0, "M6x1")
    assert threads.designation("m8", "fine")[2] == "M8x1"
    assert threads.designation("M10", 1.25)[2] == "M10x1.25"
    for bad in ("M7", "6x", "M25"):
        with pytest.raises(ModelError):
            threads.designation(bad)


class FakeFace:
    def __init__(self, ident, kind="plane", normal=None, origin=(0, 0, 0), radius=None, concave=False, area=1.0,
                 box=((0, 0, 0), (1, 1, 1)), feature="", axis=None):
        self.id, self.type, self.normal, self.origin = ident, kind, normal, origin
        self.radius, self.concave, self.area, self.box = radius, concave, area, box
        self.feature, self.axis, self.edges, self.tg, self.obj = feature, axis, [], None, None
        self.minor = self.half_angle = None

    def describe(self):
        return self.id


def box_topo():
    t = refs.Topology.__new__(refs.Topology)
    mk = FakeFace
    t.faces = [mk("f1", normal=(-1, 0, 0), origin=(0, 0, 0)), mk("f2", normal=(0, 1, 0), origin=(0, 30, 0)),
               mk("f3", normal=(1, 0, 0), origin=(50, 0, 0)), mk("f4", normal=(0, -1, 0), origin=(0, 0, 0)),
               mk("f5", normal=(0, 0, 1), origin=(0, 0, 10)), mk("f6", normal=(0, 0, -1), origin=(0, 0, 0)),
               mk("f7", "cylinder", radius=3, concave=True, axis=(0, 0, 1), origin=(10, 10, 0),
                  box=((7, 7, 0), (13, 13, 10)))]
    t.edges = []
    return t


def test_side_selector_is_unique_and_deterministic():
    t = box_topo()
    assert refs.select_faces(t, {"side": "top"}).id == "f5"
    assert refs.select_faces(t, "left").id == "f1"
    assert refs.select_faces(t, {"diameter": 6, "kind": "hole"}).id == "f7"


def test_ambiguous_selector_lists_candidates_and_never_picks():
    t = box_topo()
    with pytest.raises(refs.Ambiguous) as e:
        refs.select_faces(t, {"type": "plane"})
    assert len(e.value.candidates) == 6
    with pytest.raises(ModelError):
        refs.select_faces(t, {"diameter": 99})
    with pytest.raises(ModelError):
        refs.select_faces(t, {"colour": "red"})


def test_plane_distance_between_parallel_faces_is_wall_thickness():
    t = box_topo()
    assert measure.plane_distance(t.faces[4], t.faces[5]) == 10.0
    with pytest.raises(ModelError):
        measure.plane_distance(t.faces[0], t.faces[4])


class FakeTx:
    def __init__(self):
        self.aborted = self.ended = False

    def End(self):
        self.ended = True

    def Abort(self):
        self.aborted = True


class FakeApp:
    def __init__(self):
        self.tx = FakeTx()
        self.TransactionManager = self

    def StartTransaction(self, doc, name):
        return self.tx


class FakeFeatures:
    Count = 0


class FakeCd:
    Features = FakeFeatures()


def make_kernel():
    k = kernel.Kernel.__new__(kernel.Kernel)
    k.app, k.doc, k.cd, k.tg = FakeApp(), object(), FakeCd(), None
    k.sketches, k.current, k.work, k.log = {}, None, {}, []
    k.prune = lambda: None
    return k


def test_failed_check_aborts_the_transaction_and_is_reported():
    k = make_kernel()
    k._handlers = lambda: {"probe": lambda p: k.step("probe", lambda rep: rep.compare("size", 10.0, 10.5)) and ({}, None)}
    res = k.run("probe", {})
    assert not res["ok"] and k.app.tx.aborted and not k.app.tx.ended
    assert res["checks"][0]["ok"] is False and "undone" in res["message"]


def test_successful_step_commits_and_unknown_action_is_refused():
    k = make_kernel()
    k._handlers = lambda: {"probe": lambda p: (lambda out: ({"summary": "ok"}, out[1]))(
        k.step("probe", lambda rep: rep.compare("size", 10.0, 10.001)))}
    res = k.run("probe", {})
    assert res["ok"] and k.app.tx.ended and not k.app.tx.aborted
    assert not k.run("nope", {})["ok"]


def test_enums_match_documented_values():
    from core.inventor import enums

    assert enums.JOIN == 20481 and enums.CUT == 20482 and enums.NEW_BODY == 20485
    assert enums.SURFACE_NAMES[enums.SURF_CYLINDER] == "cylinder"
    assert enums.HEALTH_NAMES[enums.HEALTH_OK] == "ok" and enums.HEALTH_OK in enums.HEALTHY


def test_fcommon_refuses_missing_and_non_positive_dimensions():
    from core.inventor import fcommon

    assert fcommon.positive("12,5", "distance") == 12.5
    for bad in (None, "", 0, -3, "abc"):
        with pytest.raises(ModelError):
            fcommon.positive(bad, "distance")
    assert fcommon.mm(10) == "10 mm" and fcommon.deg(2.5) == "2.5 deg"


def test_features_more_expected_hole_centre_from_two_edges():
    from core.inventor import features_more

    face = FakeFace("f5", normal=(0, 0, 1), origin=(0, 0, 10), box=((0, 0, 10), (50, 30, 10)))

    class E:
        def __init__(self, a, b):
            self.start, self.end = a, b
            self.direction = geom.unit(geom.sub(b, a))

    left, front = E((0, 30, 10), (0, 0, 10)), E((0, 0, 10), (50, 0, 10))
    c = features_more._expected_centre(face, left, 10.0, front, 10.0)
    assert all(abs(a - b) < 1e-9 for a, b in zip(c, (10, 10, 10)))
    with pytest.raises(ModelError):
        features_more._expected_centre(face, left, 10.0, E((0, 5, 10), (0, 25, 10)), 5.0)


def test_sketches_api_lists_every_sketch_op():
    from core.inventor import sketches_api

    for op in ("line", "arc", "circle", "rect", "slot", "polygon", "spline", "point", "dimension", "constrain"):
        assert op in sketches_api.OPS


def test_measure_api_rounds_to_micrometres_not_hundredths():
    from core.inventor import measure_api

    assert measure_api._r(10.1234567891) == 10.123457
    assert measure_api._r([1.0000004, 2]) == [1.0, 2]


def test_feature_registry_lists_shape_and_edit_features():
    from core.inventor import features, features_edit, features_shapes

    assert set(features_shapes.FEATURES) | set(features_edit.FEATURES) <= set(features.FEATURES)
    assert {"revolve", "sweep", "loft", "chamfer", "shell", "pattern", "thread"} <= set(features.FEATURES)

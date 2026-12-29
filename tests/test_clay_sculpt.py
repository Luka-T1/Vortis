"""Free sculpting: the skin of a body, changes by voice, the starting model, and Inventor keeping up."""
import json
import math
import os
import threading
import time
from unittest.mock import MagicMock

import numpy as np
import pytest

from core import clay, clay_net, clay_plan
from core.inventor import clay as inv_clay
from core.inventor import clay_live, clay_sat


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    d = clay.Desk(tmp_path / "clay.json")
    monkeypatch.setattr(clay, "_DESK", d)
    monkeypatch.setattr(clay, "_follow_running", lambda: None)
    return d


EXACT = {"box": 64000, "cylinder": math.pi * 400 * 40, "sphere": 4 / 3 * math.pi * 8000,
         "cone": math.pi * 40 / 3 * (400 + 20 * 1.6 + 1.6 ** 2)}


@pytest.mark.parametrize("base", clay_net.BASES)
def test_a_fresh_skin_holds_the_volume_of_its_shape(base):
    mm = clay_net.points(base, clay_net.fresh(base), (40, 40, 40))
    assert clay_net.volume(base, mm) == pytest.approx(EXACT[base], rel=1e-5)


@pytest.mark.parametrize("base", clay_net.BASES)
def test_the_faces_close_into_one_solid(base):
    mm = clay_net.form(base, clay_net.points(base, clay_net.fresh(base), (40, 30, 60)), "push", 12, "right")
    s = clay_net.solid(base, mm)
    uses = [u for f in s["faces"] for u in f["loop"]]
    assert sorted(uses) == sorted((e, way) for e in range(len(s["edges"])) for way in (False, True))
    for f in s["faces"]:
        ends = [(s["edges"][e]["b"], s["edges"][e]["a"]) if against else (s["edges"][e]["a"], s["edges"][e]["b"])
                for e, against in f["loop"]]
        assert all(ends[i][1] == ends[(i + 1) % 4][0] for i in range(4))
    for e in s["edges"]:
        assert np.allclose(e["poles"][0], s["corners"][e["a"]]) and np.allclose(e["poles"][-1], s["corners"][e["b"]])
    assert len(s["corners"]) - len(s["edges"]) + len(s["faces"]) == 2


def test_the_surface_runs_through_the_points_the_user_sees():
    mm = clay_net.form("sphere", clay_net.points("sphere", clay_net.fresh("sphere"), (40, 40, 40)), "push", 9, "top")
    n = clay_net.CELLS["sphere"]
    values, _ = clay_net._basis(n, np.linspace(0, 1, n + 1))
    for ids, c in zip(clay_net.skin("sphere")[1], clay_net.poles("sphere", mm)):
        assert np.allclose(np.einsum("ia,jb,abk->ijk", values, values, c), mm[ids], atol=1e-9)


def test_fingers_turn_a_cube_into_a_free_body_that_keeps_its_place(desk):
    desk.add("box")
    before = desk.parts[0]
    mm = clay.skin(before)
    grown = clay_net.push(mm, (20, 0, 0), (10, 0, 0), 15)
    desk.sculpt(before["id"], grown.ravel().tolist())
    p = desk.parts[0]
    assert p["kind"] == "free" and p["base"] == "box" and p["name"] == "Box 1"
    assert p["size"] == pytest.approx([50, 40, 40]) and p["pos"] == pytest.approx([5, 0, 20])
    assert np.allclose(clay.skin(p) + p["pos"], grown + [0, 0, 20], atol=1e-3)
    desk.undo()
    assert desk.parts[0]["kind"] == "box"


def test_a_sculpted_body_survives_a_restart_and_a_copy(desk):
    desk.add("cylinder")
    desk.form("", "bulge", 0.4)
    desk.duplicate()
    again = clay.Desk(desk.path)
    assert [p["kind"] for p in again.parts] == ["free", "free"]
    assert again.parts[0]["net"] == desk.parts[0]["net"] == again.parts[1]["net"]
    assert again.find("valjak")["base"] == "cylinder"


@pytest.mark.parametrize("bad", [[], [1, 2, 3], ["x"] * 4614, [float("nan")] * 4614])
def test_a_broken_skin_is_refused(desk, bad):
    desk.add("box")
    with pytest.raises(clay.ClayError):
        desk.sculpt(desk.parts[0]["id"], bad)
    assert desk.parts[0]["kind"] == "box"


def test_a_body_is_never_turned_inside_out(desk):
    desk.add("box")
    with pytest.raises(clay.ClayError, match="inside out"):
        desk.sculpt(desk.parts[0]["id"], (clay.skin(desk.parts[0]) * [-1, 1, 1]).ravel().tolist())


def test_forms_by_voice(desk):
    desk.add("box", size={"height": 80})
    desk.form("", "taper", "0.5", "top")
    mm = clay.skin(desk.parts[0])
    top, low = mm[mm[:, 2] > 39.9], mm[mm[:, 2] < -39.9]
    assert np.ptp(top[:, 0]) == pytest.approx(20, abs=.1) and np.ptp(low[:, 0]) == pytest.approx(40, abs=.1)
    desk.undo()
    desk.form("", "push", -5, "top")
    assert desk.parts[0]["size"] == pytest.approx([40, 40, 80], abs=.1)
    assert clay_net.volume("box", clay.skin(desk.parts[0])) < 40 * 40 * 80
    desk.undo()
    desk.form("", "bend", 60)
    assert clay_net.volume("box", clay.skin(desk.parts[0])) == pytest.approx(128000, rel=.01)
    for args in (("bend", 400), ("push", 5, "sideways"), ("melt",), ("taper", 0)):
        with pytest.raises(clay.ClayError):
            desk.form("", *args)


def test_a_sculpted_body_still_takes_exact_sizes(desk):
    desk.add("sphere")
    desk.form("", "smooth", 3)
    p = desk.resize("", {"height": 60})
    assert p["size"][2] == 60 and p["size"][0] < 41


# ── The starting model ──────────────────────────────────────────────────────

PLAN = {"bodies": [
    {"kind": "cylinder", "role": "cut", "at": [20, 0, 5], "size": [6.6, 6.6, 14], "axis": "z"},
    {"kind": "box", "role": "solid", "at": [0, 0, 5], "size": [80, 50, 10]},
    {"kind": "cylinder", "role": "solid", "at": [0, 0, 30], "size": [30, 30, 50], "axis": "x"},
    {"kind": "dragon", "at": [0, 0, 0], "size": [1, 1, 1]}, {"kind": "box", "at": [0], "size": [1, 1, 1]}, 7]}


def test_the_answer_is_checked_and_bad_bodies_are_dropped():
    out = clay_plan.checked(PLAN)
    assert [b["kind"] for b in out] == ["box", "cylinder", "cylinder"] and out[-1]["role"] == "cut"
    assert clay.axes_of(out[1]["quat"])[2] == pytest.approx((1, 0, 0))
    assert clay.axes_of(clay_plan.AXES["y"])[2] == pytest.approx((0, 1, 0))
    for junk in (None, {}, {"bodies": []}, {"bodies": [PLAN["bodies"][0]]}, "x"):
        with pytest.raises(clay.ClayError):
            clay_plan.checked(junk)


def test_blueprint_puts_the_named_part_on_the_desk(desk, monkeypatch):
    import plugins.clay as tool

    asked = []
    real = clay_plan.draft
    monkeypatch.setattr(clay_plan, "draft", lambda *a: real(*a, ask=lambda q: asked.append(q) or PLAN))
    text = tool.run({"action": "blueprint", "name": "nosač motora", "kind": "kocka", "width": "80"})
    assert "3 bodies" in text and desk.name == "nosač motora" and len(desk.parts) == 3
    assert "nosač motora" in asked[0] and "width 80 mm" in asked[0] and "Start from: box" in asked[0]


def test_a_late_blueprint_never_overwrites_the_users_hands(desk, monkeypatch):
    import plugins.clay as tool

    def slow(*_):
        desk.form("", "round")
        return clay_plan.checked(PLAN)

    monkeypatch.setattr(clay_plan, "draft", slow)
    text = tool.run({"action": "blueprint", "name": "x", "kind": "sphere"})
    assert "already changed" in text and len(desk.parts) == 1 and desk.parts[0]["base"] == "sphere"


def test_blueprint_without_an_answer_leaves_the_starting_shape(desk, monkeypatch):
    import plugins.clay as tool

    monkeypatch.setattr(clay_plan, "draft", lambda *a: clay_plan.checked(None))
    assert tool.run({"action": "blueprint", "name": "x", "kind": "cylinder"}).startswith("Not done")
    assert desk.parts[0]["kind"] == "cylinder"


def test_voice_words_for_the_brush_the_mirror_and_the_view(desk):
    import plugins.clay as tool

    tool.run({"action": "add", "kind": "box"})
    assert "large" in tool.run({"action": "brush", "brush": "bigger"}) and desk.brush == 2
    tool.run({"action": "mirror", "enabled": True})
    assert desk.mirror
    tool.run({"action": "mirror", "enabled": False})
    assert not desk.mirror
    n = desk.cam[0]
    tool.run({"action": "view", "view": "top"})
    assert desk.cam == [n + 1, "top"]
    assert tool.run({"action": "form", "op": "twist", "amount": "30"}).startswith("Done")
    assert tool.run({"action": "view", "view": "moon"}).startswith("Not done")


# ── Inventor ────────────────────────────────────────────────────────────────

@pytest.fixture()
def app(monkeypatch):
    monkeypatch.setattr(clay_live, "constant", lambda app, name: name)
    monkeypatch.setattr(clay_live.ops, "new_part", lambda app, name="": "new part")
    monkeypatch.setattr(clay_live.ops, "set_view", lambda *a: "iso")
    a = MagicMock()
    a.ActiveDocument.ComponentDefinition.SurfaceBodies.Count = 0
    return a


def test_a_sculpted_body_is_handed_over_as_spline_faces(app, desk):
    desk.add("box")
    p = desk.form("", "round")
    app.TransientBRep.ReadFromFile.side_effect = RuntimeError("not today")      # the way without a file
    clay_live.transient(app, p)
    d = app.TransientBRep.CreateSurfaceBodyDefinition.return_value
    assert d.VertexDefinitions.Add.call_count == 8 and d.EdgeDefinitions.Add.call_count == 12
    tg = app.TransientGeometry
    assert tg.CreateBSplineSurface.call_count == 6
    order, poles, ku, kv, weights, periodic = tg.CreateBSplineSurface.call_args[0]
    assert order == [4, 4] and len(poles) == 17 * 17 * 3 and len(ku) == len(kv) == 17 + 4 and len(weights) == 289
    assert max(abs(v) for v in poles) < 2.2       # centimetres


def test_the_picture_stands_where_the_body_stands(desk):
    desk.add("box", size={"width": 40, "depth": 20, "height": 10})
    desk.turn("", "z", 90)
    desk.move("", {"x": 100})
    xyz, tri = clay_live.picture(desk.scene())
    a = np.array(xyz).reshape(-1, 3) * 10
    assert a.min(axis=0) == pytest.approx([90, -20, 0]) and a.max(axis=0) == pytest.approx([110, 20, 10])
    assert min(tri) == 1 and max(tri) == len(a)


def test_one_feature_is_redefined_instead_of_piling_up(app, desk):
    desk.add("box")
    desk.add("cylinder", "cut")
    m = clay_live.Mirror(app)
    m.build(desk.scene())
    m.show(desk.scene())
    m.show(desk.scene())
    m.build(desk.scene())
    feats = m.cd.Features.NonParametricBaseFeatures
    assert feats.AddByDefinition.call_count == 1 and m.feature.Redefine.call_count == 1
    assert [c[0][2] for c in app.TransientBRep.DoBoolean.call_args_list] == ["kBooleanTypeDifference"] * 2
    assert m.index.PutIndices.call_count == 1 and m.coords.PutCoordinates.call_count == 2
    m.build([])
    assert m.feature is None


def _records(text):
    return " ".join(text.split("\n", 3)[3].split()).split(" # ")[:-1]


@pytest.mark.parametrize("base", clay_net.BASES)
def test_the_file_of_a_body_is_one_closed_net_of_records(desk, base):
    desk.add(base)
    p = desk.form("", "twist", 20)
    s = clay_net.solid(base, clay.skin(p) / 10)
    rec = _records(clay_sat.text(s))
    kind = [r.split()[0] for r in rec]
    F, E, V = len(s["faces"]), len(s["edges"]), len(s["corners"])
    assert [kind.count(k) for k in ("face", "loop", "spline-surface", "coedge", "pcurve", "edge", "intcurve-curve",
                                    "vertex", "point")] == [F, F, F, 4 * F, 4 * F, E, E, V, V]
    points = [[float(v) for v in r.split()[4:]] for r in rec if r.startswith("point")]
    assert np.allclose(points, s["corners"])

    def to(r, i):
        return int(rec[r].split()[i][1:])

    for c in (i for i, k in enumerate(kind) if k == "coedge"):
        after, before, other, edge, loop, curve = (to(c, i) for i in (4, 5, 6, 7, 9, 10))
        assert to(after, 5) == c and to(before, 4) == c and to(other, 6) == c and to(other, 7) == edge
        assert [kind[i] for i in (edge, loop, curve)] == ["edge", "loop", "pcurve"]
        assert rec[c].split()[8] != rec[other].split()[8]       # neighbours walk a shared edge both ways
        ends = [to(edge, 4), to(edge, 6)][::1 if rec[c].split()[8] == "forward" else -1]
        there = to(after, 7)
        start = [to(there, 4), to(there, 6)][0 if rec[after].split()[8] == "forward" else 1]
        assert ends[1] == start
    assert all(kind[to(i, 4)] == "edge" and kind[to(i, 5)] == "point" for i, k in enumerate(kind) if k == "vertex")


def _reads(app, body):
    seen = []

    def read(path):
        seen.append((path, open(path, encoding="ascii").read()))
        return MagicMock(Count=1, Item=lambda i: body)
    app.TransientBRep.ReadFromFile.side_effect = read
    return seen


def test_a_sculpted_body_is_read_from_a_file_that_is_gone_afterwards(app, desk):
    desk.add("box", at={"x": 100, "y": 0, "z": 20})
    p = desk.form("", "round")
    body = MagicMock(IsSolid=True)
    body.Volume.return_value = clay_live.volume_mm3(p) / 1000
    seen = _reads(app, body)
    assert clay_live.transient(app, p) is body
    assert seen[0][1].endswith("End-of-ACIS-data\n") and not os.path.exists(seen[0][0])
    app.TransientBRep.CreateSurfaceBodyDefinition.assert_not_called()
    xs = [float(r.split()[4]) for r in _records(seen[0][1]) if r.startswith("point")]
    assert sum(xs) / len(xs) == pytest.approx(10, abs=.01)      # it stands in place already, in cm


@pytest.mark.parametrize("solid, share", [(False, 1), (True, 1.01)])
def test_a_file_that_gives_a_wrong_body_is_not_trusted(app, desk, solid, share):
    desk.add("box")
    p = desk.form("", "round")
    body = MagicMock(IsSolid=solid)
    body.Volume.return_value = clay_live.volume_mm3(p) / 1000 * share
    _reads(app, body)
    assert clay_live.transient(app, p) is not body
    app.TransientBRep.CreateSurfaceBodyDefinition.assert_called_once()


def test_only_the_changed_body_is_made_again_and_the_kept_ones_stay_whole(app, desk, monkeypatch):
    desk.add("box")
    desk.add("sphere", at={"x": 60, "y": 0, "z": 20})
    made = []
    monkeypatch.setattr(clay_live, "transient", lambda app, p: made.append(p["name"]) or f"body {len(made)}")
    m = clay_live.Mirror(app)
    m.build(desk.scene())
    m.build(desk.scene())
    assert made == ["Box 1", "Sphere 1"]
    desk.move("Sphere 1", {"x": 70})
    m.build(desk.scene())
    assert made == ["Box 1", "Sphere 1", "Sphere 1"] and len(m.made) == 2
    brep = app.TransientBRep
    assert [c[0] for c in brep.Copy.call_args_list] == [("body 1",)] * 3
    assert all(c[0][0] is brep.Copy.return_value for c in brep.DoBoolean.call_args_list)


def test_a_picture_costs_two_calls_once_the_hand_holds(app, desk):
    desk.add("box")
    m = clay_live.Mirror(app)
    m.build(desk.scene())
    m.show(desk.scene())
    app.reset_mock()
    m.show(desk.scene())
    assert [c[0].rsplit(".", 1)[-1] for c in app.mock_calls] == ["PutCoordinates", "Update"]


def test_after_a_failed_picture_everything_is_set_again(app, desk):
    desk.add("box")
    m = clay_live.Mirror(app)
    m.show(desk.scene())
    old, m.view = m.view, MagicMock()
    m.view.Update.side_effect = RuntimeError("window closed")
    with pytest.raises(RuntimeError):
        m.show(desk.scene())
    m.show(desk.scene())
    assert m.view is old and m.drawn is True
    m.build(desk.scene())
    assert m.drawn is False and m.node.Visible is False


class Slow:
    def __init__(self):
        self.seen, self.fail, self.open = [], None, True

    def show(self, parts):
        time.sleep(0.02)
        self.seen.append(("show", parts[0]))

    def build(self, parts):
        if self.fail:
            raise self.fail
        self.seen.append(("build", parts[0]))

    def alive(self):
        return self.open


def _follower(told):
    f = clay_live.Follower(lambda fn: fn(None), told.append)
    f.mirror = Slow()
    t = threading.Thread(target=f.run, daemon=True)
    t.start()
    return f, t


def test_only_the_newest_state_reaches_inventor_and_the_last_one_always_does():
    f, t = _follower([])
    for i in range(60):
        f([i], True)
        time.sleep(0.003)
    f(["end"], False)
    time.sleep(clay_live.CALM + 0.25)
    f.stop()
    t.join(2)
    shown = [n for kind, n in f.mirror.seen if kind == "show"]
    assert 1 < len(shown) < 20 and shown == sorted(shown)
    assert f.mirror.seen[-1] == ("build", "end")


def test_a_failed_solid_is_told_and_the_next_one_recovers():
    told = []
    f, t = _follower(told)
    f.mirror.fail = RuntimeError("no")
    f([1], False)
    time.sleep(clay_live.CALM + 0.15)
    f.mirror.fail = None
    f([2], False)
    time.sleep(clay_live.CALM + 0.15)
    assert told == ["error no", "live"]
    f.mirror.open, f.mirror.fail = False, RuntimeError("closed")
    f([3], False)
    t.join(2)
    assert told[-1] == "gone" and not t.is_alive()


def test_the_desk_tells_inventor_while_the_hand_holds_and_after_it_lets_go(desk):
    desk.add("box")
    desk.show()
    told = []
    desk.follow = lambda parts, moving: told.append((parts[0], moving))
    net = clay_net.push(clay.skin(desk.parts[0]), (0, 0, 20), (0, 0, 9), 12).ravel().tolist()
    m = {"op": "moving", "id": desk.parts[0]["id"], "net": net, "v": desk.v}
    desk.touch(dict(m, source="remote"))
    assert told == []
    desk.touch(json.loads(json.dumps(m)))
    assert told[0][1] is True and desk.parts[0]["kind"] == "box"
    desk.touch(dict(m, op="sculpt"))
    held, kept = told[0][0], told[1][0]
    assert told[1][1] is False and kept["kind"] == "free"
    assert np.allclose(clay.skin(held) + held["pos"], clay.skin(kept) + kept["pos"], atol=2e-3)
    desk.follow = None


def test_the_final_part_checks_the_volume_of_a_sculpted_body(monkeypatch, desk):
    desk.add("box")
    p = desk.form("", "bulge", 0.3)
    want = inv_clay.volume_of(p)
    totals = iter([0.0, want * 1.001, 0.0, want * 1.2])
    monkeypatch.setattr(inv_clay, "_total", lambda k: next(totals))
    monkeypatch.setattr(clay_live, "transient", lambda app, p: "body")
    monkeypatch.setattr(clay_live, "add_base", lambda app, cd, body: MagicMock())
    assert inv_clay._make(MagicMock(), p) is False
    with pytest.raises(inv_clay.ModelError):
        inv_clay._make(MagicMock(), p)

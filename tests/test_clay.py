"""The hand modelling desk: the scene, the voice tool, the two-hand grip and the
steps that turn the scene into an Inventor part."""
import math
from types import SimpleNamespace

import pytest

from core import clay, clay_hands
from core.hud_state import STATE
from core.inventor import clay as to_part, clay_live
from core.inventor.ops import ModelError


@pytest.fixture()
def desk(tmp_path, monkeypatch):
    d = clay.Desk(tmp_path / "clay.json")
    monkeypatch.setattr(clay, "_DESK", d)
    STATE.update(clay=None, doc=None, holo=None, views=[], holo_desk=False)
    yield d
    STATE.update(clay=None, doc=None, holo=None)


# ── Scene ───────────────────────────────────────────────────────────────────

def test_a_cube_stands_on_the_floor_and_the_next_body_stands_beside_it(desk):
    a = desk.add("kocka")
    assert a["name"] == "Box 1" and a["size"] == [40, 40, 40] and a["pos"] == [0, 0, 20]
    b = desk.add("valjak", size={"diameter": 20, "height": 50})
    assert b["size"] == [20, 20, 50] and b["pos"] == [40, 0, 25]
    c = desk.add("cone", on="Box 1")
    assert c["pos"] == [0, 0, 60]


def test_a_hole_goes_right_through_the_selected_body(desk):
    desk.add("box", size={"width": 60, "depth": 40, "height": 20})
    h = desk.add("rupa", "cut", {"diameter": 10})
    assert h["role"] == "cut" and h["pos"] == [0, 0, 10] and h["size"] == [10, 10, 24]


def test_a_cut_needs_something_to_cut(desk):
    with pytest.raises(clay.ClayError):
        desk.add("cylinder", "cut")
    assert desk.parts == []


def test_sizes_keep_the_body_standing_and_round_bodies_round(desk):
    desk.add("box")
    assert desk.resize("", {"height": "60"})["pos"] == [0, 0, 30]
    desk.add("cylinder")
    assert desk.resize("valjak", {"width": 12})["size"] == [12, 12, 40]
    assert desk.resize("kocka", {}, factor=2)["size"] == [80, 80, 120]
    for bad in ({"height": "0"}, {"height": "nan"}, {"diameter": 5}):
        with pytest.raises(clay.ClayError):
            desk.resize("kocka", bad)


def test_undo_redo_and_a_restart_keep_the_bodies(desk):
    desk.add("box")
    desk.turn("", "x", 90)
    desk.delete()
    assert desk.parts == [] and desk.undo() and desk.undo()
    assert desk.parts[0]["quat"] == [0, 0, 0, 1]
    assert desk.redo() and desk.parts[0]["quat"][0] == pytest.approx(math.sqrt(0.5))
    again = clay.Desk(desk.path)
    assert again.parts == desk.parts
    assert again.add("box")["name"] == "Box 2"


def test_a_copy_is_one_undo_step(desk):
    desk.add("box", size={"width": 10})
    c = desk.duplicate()
    assert c["size"] == [10, 40, 40] and c["pos"][0] == 20 and c["name"] == "Box 2"
    desk.undo()
    assert [p["name"] for p in desk.parts] == ["Box 1"]


def test_only_the_first_screen_that_reports_a_hand_counts(desk):
    desk.show()
    desk.add("box")
    p, v = desk.parts[0], desk.v
    m = {"op": "shape", "v": v, "id": p["id"], "pos": [5, 0, 20], "size": [40, 40, 40], "quat": [0, 0, 0, 1]}
    desk.touch(dict(m))
    desk.touch(dict(m, pos=[6, 0, 20]))
    assert desk.parts[0]["pos"] == [5, 0, 20]
    desk.touch({"op": "add", "kind": "box", "v": v})
    assert len(desk.parts) == 1


@pytest.mark.parametrize("bad", [{"pos": [float("nan"), 0, 0]}, {"size": [1, 2]}, {"quat": [0, 0, 0, 0]}, {"pos": 5}])
def test_a_broken_report_changes_nothing(desk, bad):
    from gui import web_hud

    desk.show()
    desk.add("box")
    before = desk.scene()
    m = {"type": "clay", "op": "shape", "v": desk.v, "id": before[0]["id"], "pos": [0, 0, 20], "size": [9, 9, 9],
         "quat": [0, 0, 0, 1]}
    web_hud.on_action(None, {**m, **bad})
    assert desk.scene() == before


def test_the_desk_takes_the_place_of_a_document_and_closes_with_everything(desk):
    from core import hud_views
    from gui import web_hud

    STATE.update(doc={"id": 1}, holo={"open": True})
    desk.show()
    assert STATE.get("doc") is None and STATE.get("holo")["open"] is False and STATE.get("clay")["open"]
    web_hud.show_doc("Brief", text="x")
    assert not STATE.get("clay")["open"] and STATE.get("doc")
    desk.show()
    assert hud_views.close() == "Closed." and not clay.is_open()


@pytest.mark.parametrize("said", ["", "display", "3d", "all"])
def test_close_the_window_closes_the_desk_and_keeps_the_bodies(desk, said):
    from core import hud_views

    desk.show()
    desk.add("box")
    assert "modelling desk" in hud_views.close_said(said)
    assert not clay.is_open() and len(desk.parts) == 1 and STATE.newest_first() == []


# ── Voice ───────────────────────────────────────────────────────────────────

def test_voice_opens_builds_and_changes(desk):
    from plugins.clay import run

    assert "on the screen" in run({"action": "open"}) and clay.is_open()
    assert "40 x 40 x 40" in run({"action": "add", "kind": "box"})
    assert "diameter 10" in run({"action": "add", "kind": "cylinder", "cut": True, "diameter": "10"})
    assert "height 60" in run({"action": "size", "target": "Cylinder 1", "height": 60})
    assert "moved" in run({"action": "move", "target": "kocka", "dx": "15"})
    assert desk.parts[0]["pos"][0] == 15
    assert run({"action": "size", "target": "sphere", "height": 3}).startswith("Not done")
    assert run({"action": "move"}).startswith("Not done")
    assert run({"action": "close"}).startswith("Closed") and len(desk.parts) == 2


def test_a_shape_asked_for_with_the_desk_closed_opens_it(desk):
    from plugins.clay import run

    run({"action": "add", "kind": "sphere"})
    assert clay.is_open()


def test_the_transfer_answers_at_once_when_quick_and_speaks_later_when_slow(desk, monkeypatch):
    import threading

    from plugins import clay as tool

    said, go = [], threading.Event()

    class Player:
        def request_say(self, text):
            said.append(text)
            go.set()

    monkeypatch.setattr(clay, "to_inventor", lambda name="": "Built in Inventor: 1 body.")
    assert tool.run({"action": "to_inventor"}, Player()).startswith("Built") and said == []
    hold = threading.Event()
    monkeypatch.setattr(clay, "to_inventor", lambda name="": hold.wait(5) and "Built in Inventor: 2 bodies.")
    monkeypatch.setattr(tool, "WAIT", 0.05)
    assert "is building" in tool.run({"action": "to_inventor"}, Player())
    hold.set()
    assert go.wait(5) and "2 bodies" in said[0]


def test_an_empty_desk_never_starts_inventor(desk, monkeypatch):
    from core.inventor import service

    monkeypatch.setattr(service, "service", lambda: pytest.fail("Inventor was started"))
    assert clay.to_inventor().startswith("Not done")


# ── Two hands ───────────────────────────────────────────────────────────────

def _hand(x, closed):
    pts = [(x, 0.5, 0.0)] * 21
    pts[0], pts[9] = (x, 0.6, 0.0), (x, 0.5, 0.0)
    pts[4], pts[8] = (x, 0.4, 0.0), (x + (0.0 if closed else 0.09), 0.4, 0.0)
    return (pts, "None", 0.0, "Right")


def test_two_hands_grip_only_when_both_are_pinched_and_survive_a_lost_frame():
    sent = []
    t = clay_hands.TwoHands(lambda: True, sent.append)
    t([_hand(0.3, True), _hand(0.7, False)], 0.0)
    assert sent == []
    t([_hand(0.7, True), _hand(0.3, True)], 0.1)
    assert len(sent) == 1 and sent[0][0] < sent[0][2]
    t([_hand(0.3, True)], 0.2)
    assert len(sent) == 1
    t([], 0.6)
    assert sent[-1] is None
    t([_hand(0.3, True), _hand(0.7, True)], 0.7)
    t([_hand(0.3, True), _hand(0.7, False)], 0.8)
    assert sent[-1] is None


def test_a_closed_desk_does_not_take_the_hands():
    sent = []
    clay_hands.TwoHands(lambda: False, sent.append)([_hand(0.3, True), _hand(0.7, True)], 0.0)
    assert sent == []


# ── Inventor ────────────────────────────────────────────────────────────────

def _body(kind="box", size=(40, 30, 20), pos=(0, 0, 10), quat=(0, 0, 0, 1), role="solid", name="Box 1"):
    return {"id": name, "name": name, "kind": kind, "role": role, "pos": list(pos),
            "size": clay.shaped(kind, size), "quat": list(quat)}


def _ops(plan):
    return [o for s in plan if s["action"] == "sketch" and not s.get("optional") for o in s["params"]["ops"]]


def test_a_straight_box_sits_on_an_offset_plane_through_its_middle():
    plan = to_part.plan(_body())
    assert plan[0]["params"] == {"kind": "plane", "method": "offset", "from": "xy", "distance": 10, "name": "Box_1_plane"}
    new, ring = _ops(plan)
    assert ring["points"] == [[-20, -15, 10], [20, -15, 10], [20, 15, 10], [-20, 15, 10]]
    assert plan[-1]["params"]["distance"] == 20 and plan[-1]["params"]["mode"] == "symmetric"
    assert {d.get("name") for s in plan if s.get("optional") for d in s["params"]["ops"]} >= {"Box_1_width", "Box_1_depth"}


def test_a_body_in_the_origin_uses_the_origin_plane():
    plan = to_part.plan(_body(pos=(0, 0, 0)))
    assert plan[0]["action"] == "sketch" and plan[0]["params"]["ops"][0]["plane"] == "xy"


def test_a_quarter_turn_uses_a_main_plane_and_a_slant_three_points():
    s = math.sqrt(0.5)
    lying = to_part.plan(_body(quat=clay.unit_quat([s, 0, 0, s]), pos=(0, 7, 15)))
    assert lying[0]["params"]["from"] == "xz" and abs(lying[0]["params"]["distance"]) == 7
    a = math.radians(15) / 2
    slant = to_part.plan(_body(quat=clay.unit_quat([math.sin(a), 0, 0, math.cos(a)])))
    assert slant[0]["params"]["method"] == "three_points"
    ring = _ops(slant)[1]["points"]
    assert math.dist(ring[0], ring[1]) == pytest.approx(40, abs=1e-5)
    assert math.dist(ring[1], ring[2]) == pytest.approx(30, abs=1e-5)


def test_the_profile_of_round_bodies_turns_into_their_volume():
    """Pappus: area times the way of its centroid must be the volume the build is checked against."""
    cone = _body("cone", (30, 30, 40), (5, 6, 20))
    pts = _ops(to_part.plan(cone))[1]["points"]
    r, h = math.dist(pts[0], pts[1]), math.dist(pts[0], pts[2])
    assert (r, h) == (15, 40)
    assert r * h / 2 * 2 * math.pi * r / 3 == pytest.approx(to_part.volume_of(cone))
    ball = _body("sphere", (30, 30, 30), (5, 6, 20))
    arc = _ops(to_part.plan(ball))[1]
    assert all(math.dist(arc[k], ball["pos"]) == pytest.approx(15) for k in ("start", "through", "end"))


class Kernel:
    """Bodies as sets of grid cells: enough to follow joins, cuts and volumes.
    Inventor joins bodies that do not touch into one body with two lumps; "apart" in `fail` refuses that."""

    def __init__(self, fail=()):
        self.bodies, self.next, self.fail, self.log = [], None, fail, []
        self.cd = self.Features = self
        self.app = self.TransientBRep = self

    Count = 1
    Copy = staticmethod(set)

    def Item(self, i):
        return self

    def Delete(self):
        self.log.append(("delete", self.bodies.pop()))

    def DoBoolean(self, a, b, kind):
        assert kind == "kBooleanTypeIntersect"
        a &= b
        if not a:
            raise RuntimeError("nothing in common")

    def run(self, action, p):
        self.log.append((action, p))
        bad = {"ok": False, "message": "refused"}
        if action == "sketch" and any(o["op"] == "dimension" for o in p["ops"]):
            return bad if "dims" in self.fail else {"ok": True, "message": ""}
        if p.get("type") in ("extrude", "revolve"):
            self.bodies.append(set(self.next.pop(0)))
        elif p.get("type") == "combine":
            a, b = self.bodies[p["base"] - 1], self.bodies[p["tools"] - 1]
            if p["operation"] == "join":
                if not a & b and "apart" in self.fail:
                    return bad
                a |= b
            else:
                if not a & b:
                    return bad
                a -= b
            if not p.get("keep_tools"):
                self.bodies.pop(p["tools"] - 1)
        return {"ok": True, "message": ""}


@pytest.fixture()
def cells(monkeypatch):
    monkeypatch.setattr(to_part.measure, "solids", lambda k: k.bodies)
    monkeypatch.setattr(to_part.measure, "body_volume", lambda b: float(len(b)))
    monkeypatch.setattr(to_part.measure, "pieces", lambda b: sum(c - 1 not in b for c in b))
    monkeypatch.setattr(clay_live, "constant", lambda app, name: name)
    monkeypatch.setattr(to_part, "volume_of", lambda p: float(p["cells"][1] - p["cells"][0]))

    def go(parts, **kw):
        k = Kernel(**kw)
        k.next = [range(*p["cells"]) for p in parts if p["role"] == "solid"] + \
                 [range(*p["cells"]) for p in parts if p["role"] == "cut"]
        return k, to_part.build(k, parts)
    return go


def _cells(name, a, b, role="solid"):
    return dict(_body(name=name, role=role), cells=(a, b))


def test_touching_bodies_become_one_and_the_cut_is_taken_away(cells):
    # B and C only meet through A, so the join has to come back to them.
    k, done = cells([_cells("B", 0, 10), _cells("C", 20, 30), _cells("A", 5, 25), _cells("Hole", 8, 12, "cut")])
    assert k.bodies == [set(range(0, 30)) - set(range(8, 12))]
    assert done["pieces"] == 1 and done["missed"] == [] and done["volume_mm3"] == 26


def test_separate_bodies_stay_separate_and_are_all_cut(cells):
    k, done = cells([_cells("A", 0, 10), _cells("B", 20, 30), _cells("Bar", 5, 25, "cut")], fail=("apart",))
    assert k.bodies == [set(range(0, 5)), set(range(25, 30))]
    assert done["pieces"] == 2 and "2 separate solids" in to_part.report(done)


def test_separate_bodies_joined_into_one_still_count_as_two(cells):
    k, done = cells([_cells("A", 0, 10), _cells("B", 20, 30), _cells("Bar", 5, 25, "cut")])
    assert k.bodies == [set(range(0, 5)) | set(range(25, 30))]
    assert done["pieces"] == 2 and "2 separate solids" in to_part.report(done)


def test_pieces_are_outer_shells_and_a_hollow_is_not_one():
    shells = [SimpleNamespace(IsVoid=v) for v in (False, True, False)]
    body = SimpleNamespace(FaceShells=SimpleNamespace(Count=3, Item=lambda i: shells[i - 1]))
    assert to_part.measure.pieces(body) == 2


def test_a_cut_beside_the_part_is_reported(cells):
    k, done = cells([_cells("A", 0, 10), _cells("Hole", 50, 55, "cut")])
    assert k.bodies == [set(range(0, 10))] and k.log[-1] == ("delete", set(range(50, 55)))
    assert done["missed"] == ["Hole"] and "touch nothing: Hole" in to_part.report(done)


def test_refused_dimensions_do_not_stop_the_part_but_are_said(cells):
    _, done = cells([_cells("A", 0, 10)], fail=("dims",))
    assert done["bare"] == ["A"] and "Without sketch dimensions: A" in to_part.report(done)


def test_a_body_with_the_wrong_volume_stops_the_build(cells, monkeypatch):
    monkeypatch.setattr(to_part, "volume_of", lambda p: 99.0)
    with pytest.raises(ModelError):
        cells([_cells("A", 0, 10)])

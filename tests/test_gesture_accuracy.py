"""Finger reading that does not depend on how the hand is turned, which hand
MediaPipe lists first, or how fast the pointer moves."""
import math
from types import SimpleNamespace as NS

import numpy as np
import pytest

import pinch_sim as sim
from core import gesture_modes as gm
from core import gesture_service as gs
from core.hand_order import HandOrder, HandWatch
from core.pinch import OneEuro, features, load_config, squared

WIDE = 16 / 9


def camera(lm, aspect=WIDE):
    """A square-unit hand as a camera of that shape reports it: y in picture heights."""
    c = (lm[4][1] + lm[8][1]) / 2
    return [(p[0], c + (p[1] - c) * aspect, p[2]) for p in lm]


def hand(roll=0.0, closed=1.0, cx=0.5, cy=0.5, scale=0.1):
    person = sim.Person(scale=scale, roll=math.radians(roll))
    return camera([tuple(p) for p in sim.project(sim.pose(person, closed), person, (cx, cy), scale)])


@pytest.mark.parametrize("closed", [0.0, 0.5, 1.0])
def test_pinch_distance_is_the_same_however_the_hand_is_turned(closed):
    ratios = [features(hand(roll, closed), 0.6, WIDE).ratio for roll in range(-90, 91, 15)]
    assert max(ratios) - min(ratios) < 0.02
    raw = [features(hand(roll, closed), 0.6).ratio for roll in range(-90, 91, 15)]
    assert max(raw) - min(raw) > 3 * (max(ratios) - min(ratios))


def test_squared_keeps_a_square_picture_untouched():
    lm = hand()
    assert squared(lm, 1.0) is lm
    assert squared([(0.2, 0.8, 0.1)], 2.0) == [(0.2, 0.4, 0.1)]


def run_items(aspect, rolls):
    """How many deliberate pinch-move-release runs reach the menu item."""
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
    import pinch_bench as pb
    from core.pinch import PinchMachine

    good = total = 0
    draw = sim.Person.draw.__func__
    try:
        for roll in rolls:
            def turned(cls, rng, _roll=roll):
                p = draw(cls, rng)
                p.roll += math.radians(_roll)
                return p

            sim.Person.draw = classmethod(turned)
            for seed in range(6):
                run = sim.build("pinch_item", 15, seed, seed % 8)
                frames, hud = [], pb.NewHud()
                r = gm.Router(hud=frames.append, mode="hud", sticky=True, aspect=aspect,
                              _pm=PinchMachine(load_config(), gm.to_unit))
                for t, lm, label, score, side in run.frames:
                    n = len(frames)
                    r.feed([] if lm is None else [(camera(lm), label, score, side)], t)
                    for p in frames[n:]:
                        hud.feed(t, p["pointer"])
                total += 1
                good += [i for _, i in hud.ran] == [run.item]
    finally:
        sim.Person.draw = classmethod(draw)
    return good, total


def test_a_sideways_hand_picks_menu_items_on_a_wide_camera():
    good, total = run_items(WIDE, (-70, 0, 70))
    assert good == total
    good, total = run_items(1.0, (-70, 70))
    assert good < total                # what ignoring the picture shape costs


def test_hud_gets_the_picture_shape_and_untouched_points():
    frames = []
    r = gm.Router(hud=frames.append, mode="hud", sticky=True, aspect=WIDE)
    lm = hand()
    r.feed([(lm, "None", 0.0, "Right")], 0.0)
    assert frames[-1]["aspect"] == round(WIDE, 4)
    assert frames[-1]["points"][8] == [round(lm[8][0], 4), round(lm[8][1], 4)]


def test_circle_drawn_in_the_air_is_a_circle_on_a_wide_camera():
    found = []
    r = gm.Router(mode="inventor", sticky=True, inventor=lambda *a: None, shape=found.append, aspect=WIDE)
    for i in range(61):
        a = 2 * math.pi * i / 60
        lm = [(0.5, 0.5, 0.0)] * 21
        lm[0], lm[9] = (0.5, 0.95, 0.0), (0.5, 0.6, 0.0)
        lm[8] = (0.5 + 0.1 * math.cos(a), 0.5 + 0.1 * WIDE * math.sin(a), 0.0)
        lm[4] = (lm[8][0] + 0.3, lm[8][1], 0.0)
        r.feed([(lm, "Pointing_Up", 0.9, "Right")], i * 0.03)
    r.feed([], 3.0)
    assert [f["shape"] for f in found] == ["circle"]


def one(cx, tag="", cy=0.5):
    return (hand(0, 0.0, cx=cx, cy=cy), tag, 0.9, "Right")


def tags(hands):
    return [h[1] for h in hands]


def test_the_followed_hand_stays_first_when_the_list_is_reordered():
    o = HandOrder()
    o.sort([one(0.3, "a")], WIDE)
    o.sort([one(0.8, "b"), one(0.3, "a")], WIDE)
    assert tags(o.sort([one(0.8, "b"), one(0.32, "a")], WIDE)) == ["a", "b"]
    assert tags(o.sort([one(0.34, "a"), one(0.8, "b")], WIDE)) == ["a", "b"]


def test_a_one_frame_ghost_and_a_double_are_not_a_second_hand():
    o = HandOrder()
    o.sort([one(0.3, "a")], WIDE)
    assert tags(o.sort([one(0.3, "a"), one(0.8, "ghost")], WIDE)) == ["a"]
    assert tags(o.sort([one(0.3, "a")], WIDE)) == ["a"]
    for _ in range(4):
        assert len(o.sort([one(0.3, "a"), one(0.305, "a")], WIDE)) == 1


def test_a_ghost_hand_does_not_break_a_pinch():
    def play(sort):
        frames = []
        r = gm.Router(hud=frames.append, mode="hud", sticky=True, aspect=WIDE)
        for i in range(20):
            hands = [(hand(0, 0.0 if i < 5 else 1.0, cx=0.4), "None", 0.0, "Right")]
            if i == 12:
                hands.append(one(0.8))
            r.feed(sort(hands), i / 20)
        return any(f["pointer"]["cancel"] for f in frames), frames[-1]["pointer"]["down"]

    o = HandOrder()
    assert play(lambda h: h) == (True, False)
    assert play(lambda h: o.sort(h, WIDE)) == (False, True)


def test_unsure_handedness_is_reported_as_unknown():
    seen = []
    svc = gs.GestureService(on_action=lambda *a: None, log=lambda *a: None)
    svc.router = NS(aspect=WIDE, shape=1, feed=lambda hands: seen.append(hands), binding=lambda g, d: "none")
    pts = [NS(x=p[0], y=p[1], z=p[2]) for p in hand()]

    def result(score):
        return NS(hand_landmarks=[pts], gestures=[], handedness=[[NS(category_name="Left", score=score)]])

    svc._handle(gs.Interpreter(), result(0.55), 0)
    svc._handle(gs.Interpreter(), result(0.97), 50)
    assert [h[0][3] for h in seen] == ["", "Left"]


class _Model:
    def __init__(self, name, log, scene):
        self.name, self.log, self.scene = name, log, scene

    def _go(self):
        self.log.append(self.name)
        hands = self.scene["hands"][:1 if self.name == "one" else 2]
        return NS(hand_landmarks=[[NS(x=p[0], y=p[1]) for p in h] for h in hands])

    def recognize(self, image):
        return self._go()

    def recognize_for_video(self, image, ts):
        return self._go()


def recogniser(scene):
    log = []
    r = gs.Recogniser.__new__(gs.Recogniser)
    r._mp = NS(Image=lambda **k: None, ImageFormat=NS(SRGB=0))
    r._one, r._two, r._look = (_Model(n, log, scene) for n in ("one", "two", "look"))
    r.watch = HandWatch()
    return r, log


def test_second_hand_is_looked_for_now_and_then_and_then_followed():
    scene = {"hands": [hand(cx=0.3)]}
    r, log = recogniser(scene)
    rgb = np.zeros((360, 640, 3), np.uint8)
    for i in range(20):
        r.read(rgb, i * 50)
    assert log.count("two") == 0 and log.count("one") == 20
    assert 3 <= log.count("look") <= 5
    scene["hands"] = [hand(cx=0.3), hand(cx=0.7)]
    counts = [len(r.read(rgb, 1000 + i * 50).hand_landmarks) for i in range(10)]
    assert counts.index(2) <= HandWatch.EVERY and counts[-1] == 2 and log[-1] == "two"
    scene["hands"] = [hand(cx=0.3)]
    for i in range(30):
        r.read(rgb, 1500 + i * 50)
    assert log[-1] == "one"


def lag(beta):
    f, worst = OneEuro(1.2, beta, 1.0), 0.0
    for i in range(40):
        t = i / 20
        x = 0.3 + 0.4 * min(max((t - 0.5) / 0.5, 0.0), 1.0)
        worst = max(worst, abs(f(x, t) - x))
    return worst


def test_pointer_keeps_up_with_a_quick_hand():
    assert lag(load_config().filter_beta) < 0.07 < 0.09 < lag(0.02)


def test_the_check_script_writes_numbers_only():
    import importlib.util
    import json
    from pathlib import Path

    path = Path(__file__).resolve().parents[1] / "scripts" / "gesture_check.py"
    spec = importlib.util.spec_from_file_location("gesture_check", path)
    check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(check)
    out = check.summary([(0.05, 20.0, 120.0, 1, 0.2, 60.0, 0.9), (0.05, 30.0, 120.0, 0, 0.0, 0.0, 0.0),
                         (0.1, 40.0, 120.0, 2, 0.3, 62.0, 0.6)])
    assert out["seen_pct"] == 67 and out["two_pct"] == 33 and out["fps"] == 15.0
    assert out["longest_gap_ms"] == 100 and out["ratio"] == 0.25 and out["side_unsure_pct"] == 50
    assert all(isinstance(v, (int, float)) for v in json.loads(json.dumps(out)).values())
    assert check.summary([])["frames"] == 0

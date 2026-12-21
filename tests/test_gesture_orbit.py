import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import gesture_modes as gm
from core import gesture_service as gs
from tests.pinch_sim import feed_run
from tests.test_gesture_modes import FakeMouse, hand


def make():
    ops = []
    r = gm.Router(inventor=lambda *a: ops.append(a), mouse=FakeMouse())
    r.set_mode("inventor")
    return r, ops


def fist(cx, cy=0.5):
    return [(hand(cx=cx, cy=cy), "Closed_Fist", 0.9, "Right")]


def pinch(cx, cy=0.5):
    return [(hand(cx=cx, cy=cy, pinch=True), "None", 0.0, "Right")]


def grab(r, cx, t=0.0):
    t = feed_run(r, [hand(cx=cx)] * 3, t)
    return feed_run(r, [hand(cx=cx, pinch=True)] * 4, t)


def test_slow_orbit_accumulates():
    r, ops = make()
    t = grab(r, 0.2)
    for i in range(101):
        r.feed(pinch(0.2 + 0.002 * i), t + i * 0.05)
    assert ops and all(o[0] == "orbit" for o in ops)
    assert abs(sum(o[1] for o in ops) - 0.198) < 0.012


def test_slow_zoom_accumulates():
    r, ops = make()
    for i in range(60):
        gap = 0.3 + 0.002 * i
        r.feed([(hand(cx=0.5 - gap / 2), "Open_Palm", 0.9, "Left"),
                (hand(cx=0.5 + gap / 2), "Open_Palm", 0.9, "Right")], i * 0.05)
    assert ops and all(o[0] == "zoom" for o in ops)
    assert abs(sum(o[1] for o in ops) - 0.118 * 4.0) < 0.02


def test_closed_fist_turns_nothing():
    r, ops = make()
    for i in range(20):
        r.feed(fist(0.3 + 0.01 * i), i * 0.05)
    assert ops == []


def test_orbit_jump_guard():
    r, ops = make()
    t = grab(r, 0.3)
    for i in range(5):
        r.feed(pinch(0.3 + 0.01 * i), t + i * 0.05)
    ops.clear()
    r.feed(pinch(0.8), t + 0.3)
    assert all(abs(o[1]) < 0.1 for o in ops)


def test_letting_go_stops_turning():
    r, ops = make()
    t = grab(r, 0.3)
    for i in range(5):
        r.feed(pinch(0.3 + 0.01 * i), t + i * 0.05)
    assert ops and all(o[0] == "orbit" for o in ops)
    t = feed_run(r, [hand(cx=0.35)] * 6, t + 0.3)
    n = len(ops)
    for i in range(5):
        r.feed([(hand(cx=0.35 + 0.01 * i), "None", 0.0, "Right")], t + i * 0.05)
    assert len(ops) == n and r._grip is None


def test_quick_stroke_flips_the_model_in_inventor():
    r, ops = make()
    for i in range(6):
        r.feed([(hand(cx=0.3 + 0.06 * i), "None", 0.0, "Right")], i * 0.04)
    assert ("orbit", r.flip_turn, 0.0) in ops
    n = len(ops)
    for i in range(6):
        r.feed([(hand(cx=0.6 - 0.06 * i), "None", 0.0, "Right")], 0.3 + i * 0.04)
    assert len(ops) == n


def test_slow_sideways_motion_is_no_flip():
    r, ops = make()
    for i in range(30):
        r.feed([(hand(cx=0.3 + 0.01 * i), "None", 0.0, "Right")], i * 0.05)
    assert ops == []


def test_poses_bind_nothing_in_inventor():
    b = gm.MODE_BINDINGS["inventor"]
    assert {b["open_palm"], b["thumb_up"], b["victory"], b["closed_fist"]} == {"none"}


def test_stale_saved_palm_override_applies(tmp_path):
    f = tmp_path / "g.json"
    f.write_text('{"modes": {"inventor": {"open_palm": "inventor_fit"}}}', encoding="utf-8")
    assert gm.load_mode_bindings(f)["inventor"]["open_palm"] == "inventor_fit"


def test_no_fist_window_drag():
    assert not hasattr(gs.GestureService, "_drag")


def test_latency_meter_averages_every_window():
    m = gs.LatencyMeter(every=10.0)
    assert m.add(10.0, 0.0) is None
    assert m.add(20.0, 5.0) is None
    assert m.add(30.0, 10.0) == 20.0
    assert m.avg_ms == 20.0 and m.last_ms == 30.0
    assert m.add(5.0, 11.0) is None

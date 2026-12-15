import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import gesture_modes as gm
from core import gesture_service as gs
from core.gestures import Frame, Interpreter
from tests.test_gesture_modes import FakeMouse, hand


def make():
    ops = []
    r = gm.Router(inventor=lambda *a: ops.append(a), mouse=FakeMouse())
    r.set_mode("inventor")
    return r, ops


def fist(cx, cy=0.5):
    return [(hand(cx=cx, cy=cy), "Closed_Fist", 0.9, "Right")]


def test_slow_orbit_accumulates():
    r, ops = make()
    for i in range(101):
        r.feed(fist(0.2 + 0.002 * i), i * 0.05)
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


def test_fist_with_thumb_on_index_orbits():
    r, ops = make()
    r.feed([(hand(cx=0.4, pinch=True), "Closed_Fist", 0.9, "Right")], 0.0)
    r.feed([(hand(cx=0.5, pinch=True), "Closed_Fist", 0.9, "Right")], 0.05)
    assert ops and all(o[0] == "orbit" for o in ops)


def test_orbit_jump_guard():
    r, ops = make()
    for i in range(5):
        r.feed(fist(0.3 + 0.01 * i), i * 0.05)
    ops.clear()
    r.feed(fist(0.8), 0.3)
    assert ops == []
    for i in range(1, 6):
        r.feed(fist(0.8), 0.3 + i * 0.05)
    assert ops == []
    r.feed(fist(0.85), 0.6)
    r.feed(fist(0.9), 0.65)
    assert ops and all(o[0] == "orbit" and 0 < o[1] < 0.1 for o in ops)


def test_label_flicker_keeps_orbit():
    r, ops = make()
    r.feed(fist(0.3), 0.0)
    r.feed(fist(0.35), 0.05)
    r.feed([(hand(cx=0.40), "None", 0.0, "Right")], 0.10)
    r.feed(fist(0.45), 0.15)
    r.feed(fist(0.50), 0.20)
    assert len(ops) >= 3 and all(o[0] == "orbit" for o in ops)
    n = len(ops)
    for i in range(3):
        r.feed([(hand(cx=0.6 + 0.05 * i), "None", 0.0, "Right")], 0.25 + i * 0.05)
    after = len(ops)
    r.feed([(hand(cx=0.9), "None", 0.0, "Right")], 0.5)
    assert len(ops) == after
    assert r._grip is None and n <= after


def test_open_palm_does_not_fit_thumb_up_does():
    b = gm.MODE_BINDINGS["inventor"]
    assert b["open_palm"] == "none" and b["thumb_up"] == "inventor_fit"

    def run(label):
        got = []
        svc = gs.GestureService(on_action=lambda a, g: got.append(a), log=lambda *a: None)
        svc.router.set_mode("inventor")
        svc.router.bindings = {m: dict(t) for m, t in gm.MODE_BINDINGS.items()}
        it = Interpreter()
        for ms in range(0, 700, 50):
            frame_hand = hand()
            svc.router.feed([(frame_hand, label, 0.95, "Right")], ms / 1000)
            ev = it.push(Frame(ms, label, 0.95, frame_hand, "Right", None))
            if ev:
                act = svc.router.binding(ev.gesture, "none")
                if act != "none":
                    got.append(act)
        return got

    assert "inventor_fit" not in run("Open_Palm")
    assert "inventor_fit" in run("Thumb_Up")


def test_stale_saved_palm_override_applies(tmp_path):
    f = tmp_path / "g.json"
    f.write_text('{"modes": {"inventor": {"open_palm": "inventor_fit"}}}', encoding="utf-8")
    assert gm.load_mode_bindings(f)["inventor"]["open_palm"] == "inventor_fit"


def test_drag_accumulates_slow_motion():
    got = []
    svc = gs.GestureService(on_action=lambda *a: None, on_drag=lambda dx, dy: got.append(dx),
                            log=lambda *a: None)
    for i in range(50):
        svc._drag([(hand(cx=0.2 + 0.002 * i), "Closed_Fist", 0.9, "Right")])
    assert got and abs(sum(got) / 1.4 - 0.096) < 0.005


def test_latency_meter_averages_every_window():
    m = gs.LatencyMeter(every=10.0)
    assert m.add(10.0, 0.0) is None
    assert m.add(20.0, 5.0) is None
    assert m.add(30.0, 10.0) == 20.0
    assert m.avg_ms == 20.0 and m.last_ms == 30.0
    assert m.add(5.0, 11.0) is None

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import gesture_modes as gm


def hand(cx=0.5, cy=0.5, scale=0.1, pinch=False):
    pts = [(cx, cy + scale, 0.0)] * 21
    pts = list(pts)
    for i in (5, 9, 13, 17):
        pts[i] = (cx, cy - scale, 0.0)
    pts[4] = (cx + 0.3 * scale, cy - scale, 0.0)
    pts[8] = (cx + (0.32 if pinch else 1.5) * scale, cy - scale, 0.0)
    return pts


class FakeMouse:
    def __init__(self):
        self.down = False
        self.moves = []
        self.presses = []

    def move(self, ux, uy):
        self.moves.append((ux, uy))

    def press(self, down):
        if down != self.down:
            self.down = down
            self.presses.append(down)


class RouterTest(unittest.TestCase):
    def make(self, mode):
        frames, ops = [], []
        r = gm.Router(hud=frames.append, inventor=lambda *a: ops.append(a), mouse=FakeMouse())
        r.set_mode(mode)
        return r, frames, ops

    def test_hud_pointer_and_pinch(self):
        r, frames, _ = self.make("hud")
        r.feed([(hand(), "None", 0.0, "Right")], 0.0)
        self.assertTrue(frames[-1]["pointer"]["on"])
        self.assertFalse(frames[-1]["pointer"]["down"])
        r.feed([(hand(pinch=True), "None", 0.0, "Right")], 0.05)
        self.assertTrue(frames[-1]["pointer"]["down"])
        r.feed([], 0.1)
        self.assertFalse(frames[-1]["pointer"]["on"])

    def test_desktop_needs_air_mouse(self):
        r, _, _ = self.make("desktop")
        r.feed([(hand(pinch=True), "None", 0.0, "Right")], 0.0)
        self.assertEqual(r.mouse.moves, [])
        r.air_mouse = True
        r.feed([(hand(pinch=True), "None", 0.0, "Right")], 0.05)
        r.feed([(hand(), "None", 0.0, "Right")], 0.1)
        self.assertEqual(r.mouse.presses, [True, False])
        self.assertEqual(len(r.mouse.moves), 2)

    def test_inventor_orbit_pan_zoom(self):
        r, _, ops = self.make("inventor")
        r.feed([(hand(cx=0.4), "Closed_Fist", 0.9, "Right")], 0.0)
        r.feed([(hand(cx=0.45), "Closed_Fist", 0.9, "Right")], 0.05)
        self.assertEqual(ops[-1][0], "orbit")
        self.assertGreater(ops[-1][1], 0)
        r.feed([(hand(cx=0.45, pinch=True), "None", 0.0, "Right")], 0.1)
        r.feed([(hand(cx=0.45, cy=0.55, pinch=True), "None", 0.0, "Right")], 0.15)
        self.assertEqual(ops[-1][0], "pan")
        r.feed([(hand(cx=0.3), "Open_Palm", 0.9, "Left"), (hand(cx=0.6), "Open_Palm", 0.9, "Right")], 0.2)
        r.feed([(hand(cx=0.25), "Open_Palm", 0.9, "Left"), (hand(cx=0.7), "Open_Palm", 0.9, "Right")], 0.25)
        self.assertEqual(ops[-1][0], "zoom")
        self.assertGreater(ops[-1][1], 0)

    def test_mode_bindings(self):
        r, _, _ = self.make("inventor")
        self.assertEqual(r.binding("swipe_left", "dismiss"), "none")
        self.assertEqual(r.binding("open_palm", "dismiss"), "inventor_fit")
        r.set_mode("desktop")
        self.assertEqual(r.binding("swipe_left", "dismiss"), "desk_back")

    def test_saved_mode_bindings_keep_navigation_only(self):
        tmp = Path(__file__).with_name("_mode_bindings.json")
        tmp.write_text('{"modes": {"inventor": {"swipe_left": "inventor_undo", "victory": "inventor_top"},'
                       ' "desktop": {"grab": "desk_paste", "swipe_up": "desk_taskview"}}}', encoding="utf-8")
        try:
            b = gm.load_mode_bindings(tmp)
        finally:
            tmp.unlink()
        self.assertEqual(b["inventor"]["swipe_left"], "none")
        self.assertEqual(b["inventor"]["victory"], "inventor_top")
        self.assertEqual(b["desktop"]["grab"], "desk_switch")
        self.assertEqual(b["desktop"]["swipe_up"], "desk_taskview")

    def test_switch_releases_mouse(self):
        r, _, _ = self.make("desktop")
        r.air_mouse = True
        r.feed([(hand(pinch=True), "None", 0.0, "Right")], 0.0)
        self.assertTrue(r.mouse.down)
        r.set_mode("hud")
        self.assertFalse(r.mouse.down)


if __name__ == "__main__":
    unittest.main()


class HudPinchTest(unittest.TestCase):
    def test_brief_pinch_dropout_does_not_release(self):
        frames = []
        r = gm.Router(hud=frames.append)
        r.set_mode("hud")
        r.feed([(hand(pinch=True), "None", 0.0, "Right")], 0.0)
        r.feed([(hand(), "None", 0.0, "Right")], 0.03)
        r.feed([(hand(), "None", 0.0, "Right")], 0.06)
        self.assertTrue(frames[-1]["pointer"]["down"])
        r.feed([(hand(pinch=True), "None", 0.0, "Right")], 0.09)
        self.assertTrue(frames[-1]["pointer"]["down"])

    def test_held_release_lets_go(self):
        frames = []
        r = gm.Router(hud=frames.append)
        r.set_mode("hud")
        r.feed([(hand(pinch=True), "None", 0.0, "Right")], 0.0)
        for i in range(1, 4):
            r.feed([(hand(), "None", 0.0, "Right")], 0.03 * i)
        self.assertFalse(frames[-1]["pointer"]["down"])

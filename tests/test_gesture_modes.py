import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import gesture_modes as gm
from pinch_sim import feed_run, still


def hand(cx=0.5, cy=0.5, scale=0.1, pinch=False):
    return still(1.0 if pinch else 0.0, cx=cx, cy=cy, scale=scale)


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
        t = feed_run(r, [hand()] * 3)
        self.assertTrue(frames[-1]["pointer"]["on"])
        self.assertFalse(frames[-1]["pointer"]["down"])
        t = feed_run(r, [hand(pinch=True)] * 4, t)
        self.assertTrue(frames[-1]["pointer"]["down"])
        feed_run(r, [None] * 8, t)
        self.assertFalse(frames[-1]["pointer"]["on"])
        self.assertTrue(frames[-1]["pointer"]["cancel"] or frames[-1]["pointer"]["end"] == "cancel")

    def test_desktop_needs_air_mouse(self):
        r, _, _ = self.make("desktop")
        t = feed_run(r, [hand()] * 3 + [hand(pinch=True)] * 4)
        self.assertEqual(r.mouse.moves, [])
        r.air_mouse = True
        t = feed_run(r, [hand()] * 6, t)
        t = feed_run(r, [hand(pinch=True)] * 4, t)
        self.assertEqual(r.mouse.presses, [])
        feed_run(r, [hand()] * 4, t)
        self.assertEqual(r.mouse.presses, [True, False])
        self.assertGreaterEqual(len(r.mouse.moves), 2)

    def test_inventor_pinch_turns_fist_does_nothing_two_hands_zoom(self):
        r, _, ops = self.make("inventor")
        r.feed([(hand(cx=0.4), "Closed_Fist", 0.9, "Right")], 0.0)
        r.feed([(hand(cx=0.42), "Closed_Fist", 0.9, "Right")], 0.05)
        self.assertEqual(ops, [])
        t = feed_run(r, [hand(cx=0.45)] * 3, 0.1)
        t = feed_run(r, [hand(cx=0.45, pinch=True)] * 4, t)
        feed_run(r, [hand(cx=0.5, pinch=True)] * 3, t)
        self.assertEqual(ops[-1][0], "orbit")
        self.assertGreater(ops[-1][1], 0)
        r.feed([(hand(cx=0.3), "Open_Palm", 0.9, "Left"), (hand(cx=0.6), "Open_Palm", 0.9, "Right")], 0.2)
        r.feed([(hand(cx=0.25), "Open_Palm", 0.9, "Left"), (hand(cx=0.7), "Open_Palm", 0.9, "Right")], 0.25)
        self.assertEqual(ops[-1][0], "zoom")
        self.assertGreater(ops[-1][1], 0)

    def test_mode_bindings(self):
        r, _, _ = self.make("inventor")
        self.assertEqual(r.binding("swipe_left", "dismiss"), "none")
        self.assertEqual(r.binding("thumb_up", "dismiss"), "none")
        r.set_mode("desktop")
        self.assertEqual(r.binding("swipe_left", "dismiss"), "none")
        self.assertEqual(r.binding("grab", "dismiss"), "none")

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
        self.assertEqual(b["desktop"]["grab"], "none")
        self.assertEqual(b["desktop"]["swipe_up"], "desk_taskview")

    def test_switch_releases_mouse(self):
        r, _, _ = self.make("desktop")
        r.air_mouse = True
        t = feed_run(r, [hand()] * 3 + [hand(pinch=True)] * 4)
        for i in range(8):
            t = feed_run(r, [hand(cx=0.5 + 0.02 * i, pinch=True)], t)
        self.assertTrue(r.mouse.down)
        r.set_mode("hud")
        self.assertFalse(r.mouse.down)


class HudPinchTest(unittest.TestCase):
    def test_brief_pinch_dropout_does_not_release(self):
        frames = []
        r = gm.Router(hud=frames.append)
        r.set_mode("hud")
        t = feed_run(r, [hand()] * 3 + [hand(pinch=True)] * 4)
        t = feed_run(r, [None] * 2, t)
        self.assertTrue(frames[-1]["pointer"]["down"])
        feed_run(r, [hand(pinch=True)] * 2, t)
        self.assertTrue(frames[-1]["pointer"]["down"])
        self.assertEqual(frames[-1]["pointer"]["end"], "")

    def test_held_release_lets_go(self):
        frames = []
        r = gm.Router(hud=frames.append)
        r.set_mode("hud")
        t = feed_run(r, [hand()] * 3 + [hand(pinch=True)] * 4)
        feed_run(r, [hand()] * 4, t)
        self.assertFalse(frames[-1]["pointer"]["down"])
        self.assertEqual(frames[-1]["pointer"]["end"], "release")

    def test_losing_the_hand_cancels_and_never_releases(self):
        frames = []
        r = gm.Router(hud=frames.append)
        r.set_mode("hud")
        t = feed_run(r, [hand()] * 3 + [hand(pinch=True)] * 4)
        feed_run(r, [None] * 10, t)
        ends = {f["pointer"]["end"] for f in frames}
        self.assertIn("cancel", ends)
        self.assertEqual(frames[-1]["pointer"]["end"], "cancel")
        self.assertNotIn("release", ends)


if __name__ == "__main__":
    unittest.main()

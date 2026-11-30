import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.gestures import DEFAULT_BINDINGS, Frame, Interpreter, load_bindings


def hand(cx=0.5, cy=0.5, scale=0.1, pinch=False):
    pts = [(cx, cy + scale, 0.0)] * 21
    pts = list(pts)
    for i in (5, 9, 13, 17):
        pts[i] = (cx, cy - scale, 0.0)
    pts[4] = (cx + 0.3 * scale, cy - scale, 0.0)
    pts[8] = (cx + (0.32 if pinch else 1.5) * scale, cy - scale, 0.0)
    return pts


class GestureTest(unittest.TestCase):
    def run_frames(self, frames):
        it = Interpreter()
        return [e.gesture for e in (it.push(f) for f in frames) if e]

    def test_held_pose_fires_once(self):
        frames = [Frame(t, "Thumb_Up", 0.9, hand()) for t in range(0, 1200, 50)]
        self.assertEqual(self.run_frames(frames), ["thumb_up"])

    def test_swipe_right(self):
        frames = [Frame(t, "None", 0.2, hand(cx=0.2 + t / 1000)) for t in range(0, 400, 50)]
        self.assertEqual(self.run_frames(frames), ["swipe_right"])

    def test_open_then_fist_is_grab(self):
        frames = [Frame(t, "Open_Palm", 0.9, hand()) for t in range(0, 200, 50)]
        frames += [Frame(t, "Closed_Fist", 0.9, hand()) for t in range(200, 400, 50)]
        self.assertEqual(self.run_frames(frames), ["grab"])

    def test_two_hands_spread(self):
        frames = [Frame(t, "Open_Palm", 0.9, hand(cx=0.45 - t / 2000), second=hand(cx=0.55 + t / 2000))
                  for t in range(0, 400, 50)]
        self.assertEqual(self.run_frames(frames), ["spread"])

    def test_pinch(self):
        frames = [Frame(0, "None", 0.1, hand()), Frame(50, "None", 0.1, hand(pinch=True))]
        self.assertEqual(self.run_frames(frames), ["pinch"])

    def test_bindings_default_and_override(self):
        tmp = Path(__file__).with_name("_bindings.json")
        tmp.write_text('{"pinch": "none", "victory": "bogus"}', encoding="utf-8")
        try:
            b = load_bindings(tmp)
        finally:
            tmp.unlink()
        self.assertEqual(b["pinch"], "none")
        self.assertEqual(b["victory"], DEFAULT_BINDINGS["victory"])

    def test_hands_never_launch_open_or_close(self):
        from core.gestures import HAND_SAFE

        self.assertTrue(set(DEFAULT_BINDINGS.values()) <= set(HAND_SAFE))
        tmp = Path(__file__).with_name("_bindings.json")
        tmp.write_text('{"open_palm": "toggle_listen", "swipe_up": "send_to_tv", "pinch": "click",'
                       ' "collapse": "dismiss"}', encoding="utf-8")
        try:
            b = load_bindings(tmp)
        finally:
            tmp.unlink()
        self.assertEqual({b["open_palm"], b["swipe_up"], b["pinch"], b["collapse"]}, {"none"})


if __name__ == "__main__":
    unittest.main()

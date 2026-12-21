from core import gesture_modes as gm
from core.pinch import Out


def hand(index=(0.47, 0.3), middle=(0.5, 0.28), thumb=(0.35, 0.7), folded=True):
    lm = [(0.5, 0.5)] * 21
    lm = list(lm)
    lm[0] = (0.5, 0.9)
    lm[9] = (0.5, 0.6)
    lm[4] = thumb
    lm[6], lm[8] = (0.47, 0.5), index
    lm[10], lm[12] = (0.5, 0.5), middle
    lm[14], lm[16] = (0.53, 0.6), (0.53, 0.7) if folded else (0.53, 0.3)
    lm[18], lm[20] = (0.56, 0.6), (0.56, 0.7) if folded else (0.56, 0.3)
    return lm


class FakeMouse:
    def __init__(self):
        self.down = False
        self.events = []

    def move(self, x, y):
        self.events.append(("move",))

    def press(self, d):
        self.down = d

    def right_click(self):
        self.events.append(("right",))

    def wheel(self, a):
        self.events.append(("wheel", a))

    def keys(self, codes):
        self.events.append(("keys", codes))


def test_scroll_pose_needs_two_fingers_together():
    assert gm.scroll_pose(hand())
    assert not gm.scroll_pose(hand(folded=False))
    assert not gm.scroll_pose(hand(middle=(0.7, 0.28)))


def test_right_pinch_is_thumb_and_middle():
    assert gm.right_pinch(hand(index=(0.3, 0.3), thumb=(0.5, 0.36)))
    assert not gm.right_pinch(hand())


def test_scroll_moves_wheel_and_not_cursor():
    r = gm.Router(mouse=FakeMouse(), mode="desktop", sticky=True, air_mouse=True)
    lm = hand()
    r._desktop(Out(x=0.5, y=0.5), lm)
    lm2 = list(lm)
    lm2[9] = (0.5, 0.55)
    r._desktop(Out(x=0.5, y=0.5), lm2)
    kinds = [e[0] for e in r.mouse.events]
    assert "wheel" in kinds and "move" not in kinds


def test_desktop_action_sends_keys_only_in_desktop_mode():
    r = gm.Router(mouse=FakeMouse(), mode="desktop", sticky=True)
    assert r.desktop_action("desk_back")
    assert r.mouse.events[-1] == ("keys", gm.DESKTOP_KEYS["desk_back"])
    r.mode = "hud"
    assert not r.desktop_action("desk_back")


def test_desktop_strokes_and_fist_run_nothing_by_default():
    assert {gm.MODE_BINDINGS["desktop"][g] for g in ("swipe_up", "swipe_left", "grab")} == {"none"}

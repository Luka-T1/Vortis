import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import gesture_help
from pinch_sim import feed_run, still
from core.gesture_modes import MODE_BINDINGS, Router
from core.gestures import DEFAULT_BINDINGS


def test_page_lists_bindings_and_state():
    html = gesture_help.page("desktop", MODE_BINDINGS["desktop"], DEFAULT_BINDINGS, False)
    assert "Back (Alt+Left)" in html and "Left click" in html and "Right click" in html
    assert "OFF" in html and "Scroll" in html
    assert "Air mouse on or off" in html


def test_page_for_inventor_has_drawing():
    html = gesture_help.page("inventor", MODE_BINDINGS["inventor"], DEFAULT_BINDINGS, True)
    assert "Orbit the model" in html and "rectangle" in html and "Undo" not in html


class FakeMouse:
    def __init__(self):
        self.moves = []
        self.log = []
        self.down = False

    def move(self, x, y):
        self.moves.append((round(x, 3), round(y, 3)))
        self.log.append("move")

    def press(self, d):
        if d != self.down:
            self.down = d
            self.log.append("down" if d else "up")

    def right_click(self):
        pass

    def wheel(self, a):
        pass


def test_cursor_stays_put_while_pinched_and_the_button_waits_for_a_drag():
    r = Router(mouse=FakeMouse(), mode="desktop", sticky=True, air_mouse=True)
    t = feed_run(r, [still(0.0)] * 4)
    t = feed_run(r, [still(1.0)] * 4, t)
    before = len(r.mouse.moves)
    assert not r.mouse.down
    t = feed_run(r, [still(1.0, cx=0.5 + 0.004 * i) for i in range(1, 5)], t)
    assert len(r.mouse.moves) == before and not r.mouse.down
    t = feed_run(r, [still(1.0, cx=0.5 + 0.04 * i) for i in range(1, 8)], t)
    assert r.mouse.down
    feed_run(r, [still(0.0, cx=0.8)] * 4, t)
    assert not r.mouse.down and r.mouse.log.count("down") == 1 and r.mouse.log[-2:].count("up") == 1


def test_losing_the_hand_before_a_drag_clicks_nothing():
    r = Router(mouse=FakeMouse(), mode="desktop", sticky=True, air_mouse=True)
    t = feed_run(r, [still(0.0)] * 4)
    t = feed_run(r, [still(1.0)] * 5, t)
    feed_run(r, [None] * 10, t)
    assert "down" not in r.mouse.log and "up" not in r.mouse.log


def test_losing_the_hand_mid_drag_lets_the_button_up():
    r = Router(mouse=FakeMouse(), mode="desktop", sticky=True, air_mouse=True)
    t = feed_run(r, [still(0.0)] * 4)
    t = feed_run(r, [still(1.0)] * 4, t)
    t = feed_run(r, [still(1.0, cx=0.5 + 0.04 * i) for i in range(1, 8)], t)
    assert r.mouse.down
    feed_run(r, [None] * 10, t)
    assert not r.mouse.down

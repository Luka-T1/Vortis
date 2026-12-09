from core import gesture_help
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
        self.down = False

    def move(self, x, y):
        self.moves.append((round(x, 3), round(y, 3)))

    def press(self, d):
        self.down = d

    def right_click(self):
        pass

    def wheel(self, a):
        pass


def hand(tip_x, pinch):
    lm = [[0.5, 0.9]] * 21
    lm = [list(p) for p in lm]
    lm[0] = [0.5, 0.9]
    lm[9] = [0.5, 0.6]
    lm[8] = [tip_x, 0.4]
    gap = 0.75 - pinch * 0.55
    lm[4] = [tip_x - gap * 0.3, 0.4]
    return lm


def test_cursor_holds_while_closing_the_pinch_then_drags():
    r = Router(mouse=FakeMouse(), mode="desktop", sticky=True, air_mouse=True)
    t = 0.0
    for x in (0.50, 0.50, 0.50):
        r._desktop(x, 0.4, hand(x, 0.0))
    r._desktop(0.5, 0.4, hand(0.5, 0.5))
    before = len(r.mouse.moves)
    for x in (0.505, 0.51, 0.515):
        r._desktop(x, 0.4, hand(x, 0.5))
    assert len(r.mouse.moves) == before
    r._desktop(0.70, 0.4, hand(0.70, 0.9))
    assert len(r.mouse.moves) == before + 1

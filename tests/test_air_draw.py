import math

from core import gesture_modes as gm


def hand(tip, label="Pointing_Up", pinch=False):
    lm = [(0.5, 0.5, 0.0)] * 21
    lm = list(lm)
    lm[0] = (0.5, 0.9, 0.0)
    lm[9] = (tip[0], 0.6, 0.0)
    lm[8] = (tip[0], tip[1], 0.0)
    lm[4] = (tip[0] + (0.01 if pinch else 0.3), tip[1], 0.0)
    return (lm, label, 0.9, "Right")


def router():
    found = []
    r = gm.Router(mode="inventor", sticky=True, inventor=lambda *a: None, shape=found.append)
    return r, found


def test_single_hand_circle_stroke_is_committed_after_pause():
    r, found = router()
    t = 0.0
    for i in range(61):
        a = 2 * math.pi * i / 60
        r.feed([hand((0.5 + 0.15 * math.cos(a), 0.5 + 0.15 * math.sin(a)))], t)
        t += 0.03
    assert not found
    r.feed([hand((0.5, 0.5), label="Open_Palm")], t + 0.5)
    assert found and found[0]["shape"] == "circle"


def test_two_pinching_hands_make_a_rectangle_on_release():
    r, found = router()
    for t in (0.0, 0.1, 0.2):
        r.feed([hand((0.3, 0.3), "None", True), hand((0.6, 0.45), "None", True)], t)
    assert not found
    r.feed([hand((0.3, 0.3), "None"), hand((0.6, 0.45), "None")], 0.4)
    assert found == [{"shape": "rectangle", "width_mm": 60.0, "depth_mm": 30.0}]


def test_two_hands_without_pinch_still_zoom():
    zooms = []
    r = gm.Router(mode="inventor", sticky=True, inventor=lambda *a: zooms.append(a), shape=lambda s: None)
    r.feed([hand((0.3, 0.5), "None"), hand((0.6, 0.5), "None")], 0.0)
    r.feed([hand((0.2, 0.5), "None"), hand((0.7, 0.5), "None")], 0.1)
    assert any(z[0] == "zoom" for z in zooms)


def test_losing_the_hand_ends_the_stroke():
    r, found = router()
    for i in range(61):
        a = 2 * math.pi * i / 60
        r.feed([hand((0.5 + 0.15 * math.cos(a), 0.5 + 0.15 * math.sin(a)))], i * 0.03)
    r.feed([], 3.0)
    assert found

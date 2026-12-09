import math

from core import airshape as a


def circle(n=60, r=0.15):
    return [(0.5 + r * math.cos(2 * math.pi * i / n), 0.5 + r * math.sin(2 * math.pi * i / n)) for i in range(n + 1)]


def poly(corners, per=12):
    pts = []
    for i, c in enumerate(corners):
        n = corners[(i + 1) % len(corners)]
        for k in range(per):
            t = k / per
            pts.append((c[0] + (n[0] - c[0]) * t, c[1] + (n[1] - c[1]) * t))
    pts.append(corners[0])
    return pts


def test_circle_is_recognised_with_diameter():
    s = a.classify(circle())
    assert s["shape"] == "circle" and 55 <= s["diameter_mm"] <= 65


def test_rectangle_is_recognised_with_sides():
    s = a.classify(poly([(0.3, 0.4), (0.6, 0.4), (0.6, 0.55), (0.3, 0.55)]))
    assert s["shape"] == "rectangle"
    assert s["width_mm"] == 60 and s["depth_mm"] == 30


def test_triangle_is_recognised():
    s = a.classify(poly([(0.3, 0.6), (0.6, 0.6), (0.45, 0.3)]))
    assert s["shape"] == "triangle"


def test_straight_stroke_is_a_line():
    s = a.classify([(0.2 + i * 0.01, 0.5) for i in range(40)])
    assert s["shape"] == "line" and s["axis"] == "x"


def test_scribble_and_tiny_strokes_are_ignored():
    assert a.classify([(0.5, 0.5)] * 5) is None
    assert a.classify([(0.5 + 0.001 * i, 0.5) for i in range(30)]) is None


def test_two_hands_make_rectangle_or_circle():
    r = a.from_hands((0.3, 0.3), (0.6, 0.45))
    assert r == {"shape": "rectangle", "width_mm": 60.0, "depth_mm": 30.0}
    c = a.from_hands((0.3, 0.5), (0.5, 0.5), "circle")
    assert c["shape"] == "circle" and c["diameter_mm"] == 40
    assert a.from_hands((0.5, 0.5), (0.51, 0.5)) is None


def test_to_params_builds_extrude():
    act, p = a.to_params({"shape": "rectangle", "width_mm": 60.0, "depth_mm": 30.0})
    assert act == "extrude" and p["width"] == 60.0 and p["distance"] == 20.0
    assert a.to_params({"shape": "line", "length_mm": 10, "axis": "x"}) == ("", {})

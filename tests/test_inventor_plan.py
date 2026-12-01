import math

import pytest

from core.inventor import plan


def ring(cx, cy, r, n=40):
    return [(cx + r * math.cos(i / n * 2 * math.pi), cy + r * math.sin(i / n * 2 * math.pi)) for i in range(n + 1)]


def rect(x0, y0, x1, y1, n=10):
    pts = []
    for i in range(n):
        pts.append((x0 + (x1 - x0) * i / n, y0))
    for i in range(n):
        pts.append((x1, y0 + (y1 - y0) * i / n))
    for i in range(n):
        pts.append((x1 - (x1 - x0) * i / n, y1))
    for i in range(n + 1):
        pts.append((x0, y1 - (y1 - y0) * i / n))
    return pts


def test_tap_is_a_point_at_the_place():
    s = plan.shape_of([(10.2, -4.9), (10.4, -5.1)])
    assert s == {"shape": "point", "x": 10.5, "y": -5.0}


def test_circle_drawn_on_top_becomes_a_standard_through_hole():
    s = plan.shape_of(ring(20, 15, 3.2))
    act, params, text = plan.to_call(s, "draw", 10)
    assert act == "hole"
    assert params["diameter"] == 6.6 and params["depth"] == "through"
    assert (params["x"], params["y"]) == (20.0, 15.0)
    assert "M6" in text


def test_tap_with_hole_tool_uses_default_clearance():
    act, params, _ = plan.to_call({"shape": "point", "x": 1, "y": 2}, "hole", 8)
    assert act == "hole" and params["diameter"] == 6.6


def test_drilled_hole_names_its_size_once():
    _, params, text = plan.to_call({"shape": "circle", "x": 0, "y": 0, "diameter_mm": 8}, "hole", 12)
    assert params["diameter"] == 8.0
    assert text == "hole drill 8"


def test_rectangle_becomes_a_pocket_that_leaves_a_floor():
    s = plan.shape_of(rect(-20, -10, 20, 10))
    act, params, text = plan.to_call(s, "pocket", 10)
    assert act == "extrude" and params["shape"] == "rectangle"
    assert params["operation"] == "cut" and params["on"] == "top"
    assert params["distance"] == 8.0
    assert params["x"] == 0 and params["y"] == 0
    assert "pocket" in text


def test_boss_joins_on_top():
    s = plan.shape_of(rect(0, 0, 30, 20))
    act, params, _ = plan.to_call(s, "boss", 10)
    assert params["operation"] == "join" and params["on"] == "top"


def test_open_stroke_becomes_a_slot_along_it():
    s = plan.shape_of([(i, 0.1 * (i % 2)) for i in range(0, 41, 2)])
    assert s["shape"] == "slot" and s["length_mm"] == 40


def test_slot_tool_turns_a_rectangle_into_a_through_slot():
    s = plan.shape_of(rect(0, 0, 40, 10))
    act, params, _ = plan.to_call(s, "slot", 6)
    assert params["shape"] == "slot" and params["distance"] == "through"
    assert params["length"] > params["width"]


def test_line_cannot_be_a_boss():
    with pytest.raises(ValueError):
        plan.to_call({"shape": "line", "length_mm": 10, "axis": "x", "x": 0, "y": 0}, "boss", 5)

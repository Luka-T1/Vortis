import math

import pytest

from core.inventor import sizes


def test_hole_snaps_to_clearance_when_close():
    assert sizes.hole(6.3) == (6.6, "M6 clearance")
    assert sizes.hole(9.4) == (9.0, "M8 clearance")


def test_hole_falls_back_to_drill_series():
    d, name = sizes.hole(26.4)
    assert d == 25.0 and name == "drill 25"


def test_wall_and_radii_come_from_the_smallest_dimension():
    assert sizes.wall([120, 80, 25]) == 2.0
    assert sizes.fillet([120, 80, 25]) == 2.5
    assert sizes.chamfer([120, 80, 25]) == 1.0
    assert sizes.wall([]) == 2.0


def test_pocket_leaves_a_floor():
    assert sizes.pocket(10) == 8.0
    assert sizes.pocket(4) == 2.5
    with pytest.raises(ValueError):
        sizes.pocket(1.8)


def test_lighten_fits_inside_the_face_with_ligaments():
    plan = sizes.lighten(120, 60, 4, center=(10, 0))
    d, pitch = plan["diameter"], plan["pitch"]
    assert plan["cols"] * plan["rows"] == len(plan["points"])
    xs = [p[0] for p in plan["points"]]
    ys = [p[1] for p in plan["points"]]
    assert math.isclose((min(xs) + max(xs)) / 2, 10, abs_tol=1e-6)
    assert max(xs) + d / 2 <= 10 + 60 - 3 and min(ys) - d / 2 >= -30 + 3
    assert pitch - d >= sizes.MIN_LIGAMENT
    assert 0 < plan["removed"] < 0.6


def test_lighten_refuses_tiny_faces():
    with pytest.raises(ValueError):
        sizes.lighten(10, 40)


def test_snap():
    assert sizes.snap(12.26, 0.5) == 12.5
    assert sizes.snap(12.26, 0) == 12.26


def test_clear_of_drops_holes_that_would_run_into_existing_cuts():
    points = [(-30, 0), (0, 0), (30, 0)]
    hole_at_25 = (20.5, -4.5, 29.5, 4.5)
    pocket_far = (-10, 30, 10, 40)
    assert sizes.clear_of(points, 18, [hole_at_25, pocket_far], 9) == [(-30, 0), (0, 0)]
    assert sizes.clear_of(points, 18, [], 9) == points

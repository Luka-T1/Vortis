import pytest

from core.inventor import ops, photo
from core import revolver


def _spec(**over):
    base = {"length": 120, "width": 72, "height": 45,
            "channel": {"width": 70, "depth": 15, "wall_thickness": 12, "floor_sag": 4},
            "holes": {"count": 2, "spacing": 50, "diameter": 9, "cbore_diameter": 15, "cbore_depth": 9},
            "text": {"value": "14", "wall": "front", "height": 9.6, "depth": 1, "x": 0},
            "confidence": "medium", "scale_from": "caliper"}
    base.update(over)
    return base


def test_channel_width_comes_from_the_walls():
    out = photo.validate(_spec())
    assert out["channel"] == {"width": 48.0, "depth": 15.0, "floor_sag": 4.0}


def test_channel_never_wider_than_part_without_wall():
    spec = _spec(channel={"width": 72, "depth": 15})
    assert photo.validate(spec)["channel"]["width"] == 66


def test_implausible_size_is_refused():
    with pytest.raises(ops.ModelError):
        photo.validate(_spec(length=2))


def test_text_fits_on_the_wall_top():
    out = photo.validate(_spec(text={"value": "14", "height": 40, "depth": 9}))
    assert out["text"]["height"] <= 12 * 0.8
    assert out["text"]["depth"] == 2
    assert out["text"]["wall"] == "front"


def test_counterbore_narrower_than_hole_is_dropped():
    out = photo.validate(_spec(holes={"count": 2, "spacing": 50, "diameter": 9, "cbore_diameter": 6,
                                      "cbore_depth": 5}))
    assert out["holes"]["cbore_diameter"] == 0 and out["holes"]["cbore_depth"] == 0


def test_holes_stay_inside_the_length():
    out = photo.validate(_spec(holes={"count": 3, "spacing": 500, "diameter": 9}))
    hs = out["holes"]
    assert (hs["count"] - 1) * hs["spacing"] + hs["diameter"] < out["length"]


def test_merge_takes_medians_and_drops_outliers():
    runs = [_spec(length=118, width=70), _spec(length=122, width=74), _spec(length=300, width=200),
            _spec(length=120, width=72)]
    out = photo.merge(runs + [None, {"length": "x"}])
    assert out["length"] == 120 and out["width"] == 72
    assert out["confidence"] == "medium"


def test_merge_drops_a_feature_most_runs_did_not_see():
    runs = [_spec(text=None), _spec(text=None), _spec()]
    assert photo.merge(runs)["text"] is None


def test_rescale_from_one_real_measurement():
    out = photo.rescale(_spec(), {"length": 60})
    assert out["length"] == 60 and out["width"] == 36 and out["height"] == 22.5
    assert out["channel"]["depth"] == 7.5 and out["holes"]["spacing"] == 25
    assert out["holes"]["diameter"] == 9


def test_describe_names_every_feature():
    text = photo.describe(photo.validate(_spec()))
    assert "120 x 72 x 45" in text and "channel 48" in text and "counterbored 15" in text and "'14'" in text


def test_model_round_is_on_both_inventor_menus():
    home = next(c for c in revolver.HOME if c.id == "inventor")
    assert any(r.arg == ("from_image", {}) for r in home.rounds)
    assert any(r.arg == ("from_image", {}) for c in revolver.INVENTOR for r in c.rounds)

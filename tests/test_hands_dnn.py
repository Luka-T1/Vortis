"""The OpenCV-DNN palm detector used when MediaPipe is missing: anchors,
decoding into frame pixels, the kept-sharp outline, and privacy's fallback."""
from __future__ import annotations

import numpy as np
import pytest

from core import hands_dnn as H


def test_anchor_grid_matches_the_model():
    a = H._anchor_grid()
    assert a.shape == (2016, 2)
    assert np.allclose(a[0], [0.5 / 24, 0.5 / 24]) and np.allclose(a[1], a[0])
    assert np.allclose(a[2], [1.5 / 24, 0.5 / 24])
    assert np.allclose(a[1152], [0.5 / 12, 0.5 / 12]) and np.allclose(a[1157], a[1152])


def _fake(i, w=24.0, h=24.0, logit=5.0):
    reg = np.zeros((1, 2016, 18), np.float32)
    reg[0, i, 2:4] = (w, h)
    reg[0, i, 4:6] = (0, 10)          # wrist below the centre
    reg[0, i, 8:10] = (0, -10)        # middle finger base above it
    sc = np.full((1, 2016, 1), -10.0, np.float32)
    sc[0, i, 0] = logit
    return reg, sc


def test_decode_maps_to_letterboxed_frame_pixels():
    # A 640x360 frame letterboxed into 192x192: scale 640, top pad 140 px.
    i = 1152 + 6 * (12 * 6 + 3)        # stride-16 cell x=3, y=6
    reg, sc = _fake(i)
    pad = np.array([0.0, (640 - 360) / 2], np.float32)
    out = H.decode(reg, sc, pad, 640.0)
    assert len(out) == 1
    score, (x1, y1, x2, y2), marks = out[0]
    assert score > 0.99
    cx, cy = (3.5 / 12) * 640, (6.5 / 12) * 640 - 140
    assert abs((x1 + x2) / 2 - cx) < 1 and abs((y1 + y2) / 2 - cy) < 1
    assert abs((x2 - x1) - 24 / 192 * 640) < 1
    assert marks.shape == (7, 2) and marks[0][1] > marks[2][1]


def test_low_scores_and_duplicates_are_dropped():
    reg, sc = _fake(10, logit=-3.0)
    assert H.decode(reg, sc, np.zeros(2, np.float32), 192.0) == []
    reg, sc = _fake(10)
    reg[0, 11] = reg[0, 10]
    sc[0, 11, 0] = 4.0                 # the same palm from the twin anchor
    assert len(H.decode(reg, sc, np.zeros(2, np.float32), 192.0)) == 1


def test_region_grows_toward_the_fingers():
    marks = np.array([[100, 140], [0, 0], [100, 60], [0, 0], [0, 0], [0, 0], [0, 0]], np.float32)
    poly = H.region((80, 80, 120, 120), marks)
    ys = poly[:, 1]
    assert ys.min() < 80 - 20 and ys.max() <= 120 + 5    # fingers up, little past the wrist


@pytest.mark.skipif(not H.available(), reason="palm model not present")
def test_real_model_runs_on_an_empty_frame():
    frame = np.zeros((360, 640, 3), np.uint8)
    assert H.palms(frame) == []


def test_privacy_falls_back_to_the_dnn_detector(monkeypatch):
    from core import privacy
    poly = np.array([[1, 1], [5, 1], [5, 5]], np.int32)
    monkeypatch.setattr(privacy, "_hand_detector", lambda: None)
    monkeypatch.setattr(H, "available", lambda: True)
    monkeypatch.setattr(H, "hand_regions", lambda frame: [poly])
    out = privacy.hand_regions(np.zeros((10, 10, 3), np.uint8))
    assert out[0] is poly and isinstance(out, privacy._Coarse)


def test_a_palm_box_never_unblurs_the_middle_of_a_face(monkeypatch):
    from core import privacy
    frame = (np.random.default_rng(0).integers(0, 255, (200, 200, 3))).astype(np.uint8)
    before = frame.copy()
    monkeypatch.setattr(privacy, "face_boxes", lambda f: [(60, 60, 140, 140)])
    monkeypatch.setattr(privacy, "_last_faces", (0.0, []))
    # A "hand" covering the whole face must still leave its middle blurred.
    monkeypatch.setattr(privacy, "hand_regions",
                        lambda f: privacy._Coarse([np.array([[0, 0], [199, 0], [199, 199], [0, 199]], np.int32)]))
    out = privacy.hide_faces(frame)
    assert not np.array_equal(out[95:105, 95:105], before[95:105, 95:105])

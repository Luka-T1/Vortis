import numpy as np
import pytest

from core import privacy

FACE = (60, 40, 140, 140)


def frame():
    rng = np.random.default_rng(1)
    return rng.integers(0, 256, (200, 200, 3), dtype=np.uint8)


@pytest.fixture(autouse=True)
def reset(monkeypatch):
    monkeypatch.setattr(privacy, "_last_faces", (0.0, []))
    monkeypatch.setattr(privacy, "hand_regions", lambda f: [])


def stub_faces(monkeypatch, boxes):
    monkeypatch.setattr(privacy, "face_boxes", lambda f: list(boxes))


def test_face_is_blurred_and_outside_is_untouched(monkeypatch):
    stub_faces(monkeypatch, [FACE])
    src = frame()
    out = privacy.hide_faces(src.copy())
    x1, y1, x2, y2 = FACE
    cx, cy = (x1 + x2) // 2, (y1 + y2) // 2
    inner = (slice(cy - 20, cy + 20), slice(cx - 20, cx + 20))
    assert out[inner].astype(int).std() < src[inner].astype(int).std() / 3
    assert np.array_equal(out[:20], src[:20])
    assert np.array_equal(out[:, :20], src[:, :20])
    assert np.array_equal(out[180:], src[180:])


def test_hand_inside_face_stays_sharp(monkeypatch):
    stub_faces(monkeypatch, [FACE])
    hand = np.array([[90, 80], [110, 80], [110, 100], [90, 100]])
    monkeypatch.setattr(privacy, "hand_regions", lambda f: [hand])
    src = frame()
    out = privacy.hide_faces(src.copy())
    assert np.abs(out[88:92, 98:102].astype(int) - src[88:92, 98:102]).mean() < 2
    assert out[110:130, 90:110].astype(int).std() < src[110:130, 90:110].astype(int).std() / 3


def test_no_hand_detector_still_blurs(monkeypatch):
    stub_faces(monkeypatch, [FACE])
    src = frame()
    out = privacy.hide_faces(src.copy())
    assert not np.array_equal(out, src)


def test_flicker_reuses_last_boxes(monkeypatch):
    stub_faces(monkeypatch, [FACE])
    privacy.hide_faces(frame())
    stub_faces(monkeypatch, [])
    src = frame()
    out = privacy.hide_faces(src.copy())
    assert not np.array_equal(out, src)
    t = privacy._last_faces[0]
    monkeypatch.setattr(privacy.time, "monotonic", lambda: t + 5)
    src = frame()
    assert np.array_equal(privacy.hide_faces(src.copy()), src)


def test_detector_error_raises_and_camera_frame_refuses(monkeypatch):
    def boom(f):
        raise ValueError("no model")

    monkeypatch.setattr(privacy, "face_boxes", boom)
    monkeypatch.setattr(privacy, "settings", lambda: {"camera_faces": "hide", "screen": "redact"})
    with pytest.raises(ValueError):
        privacy.hide_faces(frame())
    with pytest.raises(RuntimeError):
        privacy.camera_frame(frame())


def test_send_setting_skips_blur(monkeypatch):
    monkeypatch.setattr(privacy, "settings", lambda: {"camera_faces": "send", "screen": "redact"})
    monkeypatch.setattr(privacy, "face_boxes", lambda f: pytest.fail("detector used"))
    src = frame()
    assert privacy.camera_frame(src) is src

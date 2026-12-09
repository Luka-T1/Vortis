import threading
import time

import numpy as np
import pytest

from core import webcam


class _Cam:
    def __init__(self, value=0):
        self.value = value
        self.released = False

    def read(self):
        time.sleep(0.005)
        return True, np.full((2, 2, 3), self.value, dtype=np.uint8)

    def release(self):
        self.released = True


@pytest.fixture
def hub(monkeypatch):
    h = webcam._Hub()
    h.opened = []
    monkeypatch.setattr(webcam, "HUB", h)
    monkeypatch.setattr(webcam, "LINGER", 0.2)
    monkeypatch.setattr(webcam, "RETRY", 0.1)

    def fake_open():
        cam = _Cam(7)
        h.opened.append(cam)
        return cam

    monkeypatch.setattr(h, "_open", fake_open)
    yield h
    h._needs.clear()
    with h._cond:
        h._cond.notify_all()


def _wait(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.01)
    return False


def test_fresh_frame_is_reused_and_copied(hub):
    frame = np.full((4, 4, 3), 90, dtype=np.uint8)
    hub._publish(frame)
    got = webcam.frames(1)
    assert (got[0] == frame).all()
    got[0][0, 0, 0] = 1
    assert frame[0, 0, 0] == 90


def test_many_users_share_one_open_camera(hub):
    webcam.need("gestures", 30)
    assert _wait(lambda: hub._seq > 0)
    out, errors = [], []

    def snap():
        try:
            out.extend(webcam.frames(2, gap=0))
        except Exception as e:
            errors.append(e)

    threads = [threading.Thread(target=snap) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    webcam.drop("gestures")
    assert not errors and len(out) == 16
    assert len(hub.opened) == 1


def test_camera_is_released_once_nobody_needs_it(hub):
    webcam.frames(1)
    assert _wait(lambda: hub._thread is None)
    assert hub.opened and all(c.released for c in hub.opened)


def test_missing_camera_fails_fast_with_a_reason(hub, monkeypatch):
    monkeypatch.setattr(hub, "_open", lambda: None)
    start = time.monotonic()
    with pytest.raises(RuntimeError, match="not available"):
        webcam.frames(1)
    assert time.monotonic() - start < 2.0

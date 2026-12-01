import time

import numpy as np

from core import webcam


def test_streamed_frame_is_reused_without_opening_the_camera(monkeypatch):
    def no_open():
        raise AssertionError("the camera was opened while the stream is live")

    monkeypatch.setattr(webcam, "borrowed", no_open)
    frame = np.full((4, 4, 3), 90, dtype=np.uint8)
    webcam.publish(frame)
    got = webcam.frames(2, gap=0)
    assert len(got) == 2 and (got[0] == frame).all()
    got[0][0, 0, 0] = 1
    assert frame[0, 0, 0] == 90


def test_stale_stream_falls_back_to_the_camera(monkeypatch):
    opened = []

    class Cam:
        def read(self):
            return True, np.zeros((2, 2, 3), dtype=np.uint8)

    from contextlib import contextmanager

    @contextmanager
    def fake():
        opened.append(1)
        yield Cam()

    monkeypatch.setattr(webcam, "borrowed", fake)
    webcam.publish(np.ones((2, 2, 3), dtype=np.uint8))
    webcam._live["at"] = time.monotonic() - 5
    assert webcam.frames(1)[0].sum() == 0
    assert opened == [1]


def test_borrowing_releases_other_holders_first(monkeypatch):
    from core import webcam

    calls = []
    webcam.on_borrow(lambda: calls.append("released"))
    try:
        webcam.release_others()
    finally:
        webcam._releasers.clear()
    assert calls == ["released"]

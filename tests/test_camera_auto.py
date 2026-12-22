import numpy as np

from core import cameras


class Cam:
    def __init__(self, frames):
        self.frames, self.released = frames, False

    def isOpened(self):
        return True

    def read(self):
        return True, next(self.frames)

    def release(self):
        self.released = True


def live():
    rng = np.random.default_rng(1)
    while True:
        yield rng.integers(0, 255, (24, 32, 3), dtype=np.uint8)


def frozen():
    still = np.random.default_rng(2).integers(0, 255, (24, 32, 3), dtype=np.uint8)
    while True:
        yield still


def flat():
    while True:
        yield np.full((24, 32, 3), 16, dtype=np.uint8)


def test_films_tells_a_live_camera_from_a_frozen_or_flat_picture():
    assert cameras.films(Cam(live()), pause=0)
    assert not cameras.films(Cam(frozen()), pause=0)
    assert not cameras.films(Cam(flat()), pause=0)


def test_automatic_choice_skips_cameras_that_do_not_film(monkeypatch):
    monkeypatch.setattr(cameras, "films", lambda cap, **k: cap.kind == "live")
    opened = {}

    def opener(i):
        cam = Cam(None)
        cam.kind = {0: "frozen", 1: "flat", 2: "live"}[i]
        opened[i] = cam
        return cam

    cams = [{"index": 0}, {"index": 1}, {"index": 2}]
    assert cameras.auto_index(cams, opener=opener, refresh=True) == 2
    assert all(c.released for c in opened.values())
    cameras._auto[0] = None


def test_nothing_films_falls_back_to_the_first(monkeypatch):
    monkeypatch.setattr(cameras, "films", lambda cap, **k: False)
    assert cameras.auto_index([{"index": 0}, {"index": 1}], opener=lambda i: Cam(None), refresh=True) == 0
    cameras._auto[0] = None


def test_webcam_uses_the_automatic_choice_only_when_nothing_is_saved(monkeypatch):
    from core import webcam
    import memory.config_manager as cm
    monkeypatch.setattr(cameras, "chosen", lambda cams=None: None)
    monkeypatch.setattr(cameras, "auto_index", lambda: 4)
    monkeypatch.setattr(cm, "load_api_keys", lambda: {})
    assert webcam._index() == 4
    monkeypatch.setattr(cm, "load_api_keys", lambda: {"camera_index": 0})
    assert webcam._index() == 0

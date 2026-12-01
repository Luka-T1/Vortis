import time

import pytest

from core.hud_state import STATE

web_hud = pytest.importorskip("gui.web_hud")


class _Cam:
    def __init__(self):
        self.released = False

    def read(self):
        return True, "frame"

    def isOpened(self):
        return True

    def release(self):
        self.released = True


class _Sink:
    def __init__(self, on):
        self.on = on
        self.frame = None
        self.at = 0.0


def test_default_backdrop_is_off():
    from core.hud_state import HudState

    assert HudState().get("camera_backdrop") is False


def test_tee_feeds_the_backdrop_only_while_on():
    from core import webcam

    sink = web_hud.Backdrop()
    webcam.subscribe(sink.take)
    try:
        cam = web_hud._TeeCam(_Cam(), sink)
        assert cam.read() == (True, "frame")
        assert sink.frame is None
        sink.on = True
        before = time.monotonic()
        assert cam.read() == (True, "frame")
        assert sink.frame == "frame"
        assert sink.at >= before
    finally:
        webcam._listeners.remove(sink.take)


def test_tee_delegates_to_the_camera():
    inner = _Cam()
    cam = web_hud._TeeCam(inner, _Sink(True))
    assert cam.isOpened()
    cam.release()
    assert inner.released


def test_camera_backdrop_toggles_and_sets():
    STATE.update(camera_backdrop=False)
    assert web_hud.camera_backdrop() == "Camera backdrop on."
    assert STATE.get("camera_backdrop") is True
    assert web_hud.camera_backdrop(False) == "Camera backdrop off."
    assert STATE.get("camera_backdrop") is False
    assert web_hud.camera_backdrop(True) == "Camera backdrop on."
    assert STATE.get("toast")["text"] == "CAMERA BACKDROP ON"
    STATE.update(camera_backdrop=False)


def test_menu_lists_the_camera():
    assert "CAMERA" in web_hud.MENU


def test_home_screen_is_the_camera_after_the_intro():
    STATE.update(camera_backdrop=False)
    web_hud.enter_home()
    assert STATE.get("camera_backdrop") is True
    assert web_hud.INTRO_MS > 0
    STATE.update(camera_backdrop=False)

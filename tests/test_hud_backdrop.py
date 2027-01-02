import time

import pytest

from core.hud_state import STATE

web_hud = pytest.importorskip("gui.web_hud")


def test_default_backdrop_is_off():
    from core.hud_state import HudState

    assert HudState().get("camera_backdrop") is False


def test_hud_page_never_opens_the_camera_itself():
    from pathlib import Path

    page = (Path(web_hud.__file__).parent / "web_hud" / "hud.html").read_text(encoding="utf-8")
    assert "getUserMedia" not in page


def test_camera_backdrop_toggles_and_sets(monkeypatch):
    from memory import config_manager

    monkeypatch.setattr(config_manager, "save_camera_home", lambda on: None)
    STATE.update(camera_backdrop=False)
    assert web_hud.camera_backdrop() == "Camera backdrop on."
    assert STATE.get("camera_backdrop") is True
    assert web_hud.camera_backdrop(False) == "Camera backdrop off."
    assert STATE.get("camera_backdrop") is False
    assert web_hud.camera_backdrop(True) == "Camera backdrop on."
    assert STATE.get("toast")["text"] == "CAMERA BACKDROP ON"
    STATE.update(camera_backdrop=False)


def test_menu_lists_the_camera():
    assert "CAMERA" in web_hud.main_menu()


def test_home_screen_is_the_camera_after_the_intro(monkeypatch):
    from memory import config_manager

    monkeypatch.setattr(config_manager, "get_camera_home", lambda: True)
    STATE.update(camera_backdrop=False)
    web_hud.enter_home()
    assert STATE.get("camera_backdrop") is True
    assert web_hud.INTRO_MS > 0
    STATE.update(camera_backdrop=False)

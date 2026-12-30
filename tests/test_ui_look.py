from pathlib import Path

import pytest

from memory import config_manager as cm

web_hud = pytest.importorskip("gui.web_hud")
PAGE = (Path(web_hud.__file__).parent / "web_hud" / "hud.html").read_text(encoding="utf-8")


@pytest.fixture
def store(monkeypatch):
    data = {}
    monkeypatch.setattr(cm, "load_api_keys", lambda: data)
    monkeypatch.setattr(cm, "_save_flag", lambda k, v: data.__setitem__(k, v))
    monkeypatch.setattr(cm, "system_reduces_animations", lambda: False)
    return data


def test_defaults(store):
    assert cm.get_ui_look() == {"motion": "full", "backdrop": "grid", "glow": True,
                                "scanlines": False, "boot_animation": True,
                                "centre": "none", "glass": "normal", "parallax": False}


def test_bad_values_fall_back(store):
    store["ui_look"] = {"motion": "warp", "backdrop": 7, "glow": "yes", "scanlines": None,
                        "boot_animation": 1}
    assert cm.get_ui_look() == cm.UI_LOOK_DEFAULTS
    store["ui_look"] = "garbage"
    assert cm.get_ui_look() == cm.UI_LOOK_DEFAULTS


def test_save_validates_and_merges(store):
    out = cm.save_ui_look({"motion": "off", "backdrop": "nope", "glow": False})
    assert out["motion"] == "off" and out["backdrop"] == "grid" and out["glow"] is False
    assert cm.get_ui_look()["motion"] == "off"


def test_reduce_animations_is_the_default_motion(store, monkeypatch):
    monkeypatch.setattr(cm, "system_reduces_animations", lambda: True)
    assert cm.get_ui_look()["motion"] == "calm"
    cm.save_ui_look({"motion": "full"})  # an explicit choice wins
    assert cm.get_ui_look()["motion"] == "full"


def test_probe_failure_assumes_full(monkeypatch):
    import ctypes
    monkeypatch.setattr(ctypes, "windll", None, raising=False)
    assert cm.system_reduces_animations() is False


def test_hud_has_look_function_and_motion_factor():
    assert "function look(o)" in PAGE and "look," in PAGE.split("window.VORTIS=")[1].split("\n")[0]
    assert "s.ui_look" in PAGE
    assert "tA+=(raw-tL)*MOT" in PAGE.split("function frame(now)")[1]
    assert "MOTION_K" in PAGE and "look-noglow" in PAGE and "sc.id='scan'" in PAGE
    assert "CC BY-NC 4.0" in PAGE
    assert "CC BY-NC 4.0" in cm.get_ui_look.__doc__


def test_python_pushes_look_to_the_hud(store):
    from core.hud_state import STATE
    out = web_hud.set_ui_look(motion="calm", scanlines=True)
    assert STATE.get("ui_look") == out
    assert out["motion"] == "calm" and out["scanlines"] is True
    assert cm.get_ui_look()["motion"] == "calm"
    assert "ui_look=_current_look()" in Path(web_hud.__file__).read_text(encoding="utf-8")

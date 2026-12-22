from pathlib import Path

import pytest

from memory import config_manager as cm
from plugins import hud_look

web_hud = pytest.importorskip("gui.web_hud")
PAGE = (Path(web_hud.__file__).parent / "web_hud" / "hud.html").read_text(encoding="utf-8")


@pytest.fixture
def store(monkeypatch):
    data = {}
    monkeypatch.setattr(cm, "load_api_keys", lambda: data)
    monkeypatch.setattr(cm, "_save_flag", lambda k, v: data.__setitem__(k, v))
    monkeypatch.setattr(cm, "system_reduces_animations", lambda: False)
    pushed = []
    monkeypatch.setattr(web_hud.STATE, "update", lambda **kw: pushed.append(kw))
    data["pushed"] = pushed
    return data


def test_stars_backdrop_is_saved_and_pushed(store):
    said = hud_look.run({"backdrop": "stars"})
    assert said.startswith("Gotovo") and "zvezde" in said
    assert store["ui_look"]["backdrop"] == "stars"
    assert store["pushed"][-1]["ui_look"]["backdrop"] == "stars"


def test_other_options_are_kept(store):
    hud_look.run({"glow": False})
    hud_look.run({"backdrop": "plain", "motion": "calm"})
    look = store["ui_look"]
    assert look["glow"] is False and look["backdrop"] == "plain" and look["motion"] == "calm"


def test_bad_value_is_reported(store):
    said = hud_look.run({"backdrop": "lava"})
    assert "backdrop" in said and store["ui_look"]["backdrop"] == "grid"


def test_no_arguments_describes_the_look(store):
    assert hud_look.run({}).startswith("Trenutni izgled") and "ui_look" not in store


def test_page_draws_stars_and_rebuilds_on_change():
    assert "function stars(" in PAGE and "BG==='stars'" in PAGE and "R.build();}" in PAGE

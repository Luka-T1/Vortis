"""The plugins panel on the HUD: opened by voice or the menu, hides itself."""
from __future__ import annotations

import pytest

from core import home_menu, hud_views
from core.hud_state import STATE


@pytest.fixture(autouse=True)
def clean():
    STATE.update(views=[])
    hud_views._touched.clear()
    yield
    STATE.update(views=[])


def test_show_and_hide_plugins_by_voice_names():
    assert hud_views.show("plugins").startswith("Plugins")
    assert "plugins" in hud_views.open_views()
    assert hud_views.close("plugins") == "Plugins closed."
    assert hud_views.resolve("extensions") == "plugins"


def test_auto_hides_after_idle_and_touch_restarts_clock():
    hud_views.show("plugins")
    hud_views.show("models")
    t0 = hud_views._touched["plugins"]
    assert hud_views.expire(t0 + 10) == []
    hud_views.touch("plugins")
    t1 = hud_views._touched["plugins"]
    assert hud_views.expire(t1 + 19) == []
    assert hud_views.expire(t1 + 21) == ["plugins"]
    assert hud_views.open_views() == ["models"]


def test_rows_show_name_short_description_and_state():
    rows = hud_views.plugin_rows([
        {"name": "zeta", "description": "Does z. More words.", "valid": True, "enabled": False},
        {"name": "alpha", "description": "Does a.", "valid": True, "enabled": True},
        {"name": "broken", "description": "", "error": "missing x", "valid": False},
        {"name": "open_app", "description": "dup", "valid": False, "builtin": True},
    ])
    assert rows == [["alpha", "Does a.", "ON"], ["zeta", "Does z", "OFF"], ["broken", "missing x", "ERROR"]]


def test_menu_entry_in_maker_and_catalog_not_essentials():
    maker = [i["label"] for i in home_menu.TEMPLATES["maker"]["items"]]
    assert "PLUGINS" in maker and len(maker) <= home_menu.MAX
    assert "PLUGINS" not in [i["label"] for i in home_menu.TEMPLATES["essentials"]["items"]]
    assert home_menu.catalog()["PLUGINS"] == {"label": "PLUGINS", "kind": "panel", "target": "plugins"}
    assert home_menu.clean({"label": "PLUGINS", "kind": "panel", "target": "plugins"})

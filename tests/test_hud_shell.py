import json

import pytest

from core import hud_views
from core.dock import DEFAULT, Dock
from core.hud_state import STATE
from core.inbox import Inbox, ago


@pytest.fixture(autouse=True)
def clean():
    STATE.update(views=[], doc=None, holo=None, holo_desk=False, camera_backdrop=False)
    yield
    STATE.update(views=[], doc=None, holo=None, holo_desk=False, camera_backdrop=False)


def test_show_by_alias_and_cap():
    assert hud_views.show("greške").startswith("Logger")
    for p in ("devices", "models", "tasks"):
        hud_views.show(p)
    assert STATE.get("views") == ["devices", "models", "tasks"]
    hud_views.show("devices")
    assert STATE.get("views") == ["models", "tasks", "devices"]
    assert "no" in hud_views.show("weather").lower()


def test_close_one_all_then_holo_desk():
    hud_views.show("logger")
    hud_views.show("models")
    hud_views.close("logger")
    assert STATE.get("views") == ["models"]
    STATE.update(doc={"id": 1})
    hud_views.holo_desk(True)
    assert STATE.get("camera_backdrop") is True
    assert hud_views.close() == "Closed."
    assert STATE.get("views") == [] and STATE.get("doc") is None and STATE.get("holo_desk")
    assert hud_views.close() == "Holo desk closed."
    assert not STATE.get("holo_desk") and not STATE.get("camera_backdrop")


def test_inbox_newest_first_and_keyed():
    box = Inbox()
    box.add("task", "Report ready")
    box.add("radar", "3 new hackathons", key="radar")
    box.add("radar", "4 new hackathons", key="radar")
    rows = box.rows(now=box._rows[-1]["t"] + 125)
    assert rows[0] == ["RADAR", "4 new hackathons", "2 MIN"]
    assert [r[1] for r in rows] == ["4 new hackathons", "Report ready"]
    assert ago(30) == "NOW" and ago(7200) == "2 H" and ago(90000) == "1 D"


def test_dock_add_remove_persist(tmp_path):
    path = tmp_path / "dock.json"
    d = Dock(path)
    assert d.items() == DEFAULT
    assert d.add("Google", "url", "www.google.com") == "GOOGLE is on the dock."
    assert d.find("google")["target"] == "https://www.google.com"
    assert "allowed list" in d.add("Insta", "app", "instagram")
    assert "needs" in d.add("Bad", "panel", "weather")
    assert Dock(path).find("GOOGLE")
    assert d.remove("logger") == "LOGGER is off the dock."
    assert "not on the dock" in d.remove("logger")
    saved = json.loads(path.read_text(encoding="utf-8"))
    assert [i["label"] for i in saved][-1] == "GOOGLE"


def test_dock_ignores_bad_saved_items(tmp_path):
    path = tmp_path / "dock.json"
    path.write_text(json.dumps([{"label": "X", "kind": "url", "target": "file:///c:/x"},
                                {"label": "Calc", "kind": "app", "target": "calculator"}]), encoding="utf-8")
    assert [i["label"] for i in Dock(path).items()] == ["CALC"]


def test_plugin_round_trip(tmp_path, monkeypatch):
    import core.dock as dock_mod
    from plugins import hud_panels

    monkeypatch.setattr(dock_mod, "_DOCK", Dock(tmp_path / "dock.json"))
    assert hud_panels.run({"action": "show", "panel": "errors"}) == "Logger is on the screen."
    assert hud_panels.run({"action": "dock_add", "label": "Google", "url": "google.com"}) == "GOOGLE is on the dock."
    assert any(i["label"] == "GOOGLE" for i in STATE.get("dock"))
    assert "Google" in hud_panels.run({"action": "dock_list"})
    assert hud_panels.run({"action": "close"}) == "Closed."
    assert hud_panels.run({"action": "holo_on"}) == "Holo desk on."


def test_radial_hooks_take_over_menu_and_picks():
    from types import SimpleNamespace

    from gui import web_hud

    picked = []
    web_hud.RADIAL.source = lambda: ("INVENTOR", ["ORBIT", "SECTION"])
    web_hud.RADIAL.handler = lambda item: picked.append(item) or item == "ORBIT"
    try:
        feeder = web_hud.Feeder.__new__(web_hud.Feeder)
        feeder.win = SimpleNamespace()
        feeder._menu_sig = ([], "")
        feeder.menu()
        assert STATE.get("menu") == ["ORBIT", "SECTION"] and STATE.get("menu_app") == "INVENTOR"
        web_hud.on_action(SimpleNamespace(), {"type": "menu", "item": "ORBIT"})
        assert picked == ["ORBIT"]
    finally:
        web_hud.RADIAL.source = web_hud.RADIAL.handler = None

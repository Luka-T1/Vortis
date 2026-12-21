import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from core import gesture_help
from pinch_sim import feed_run, still
from core.gesture_modes import MODE_BINDINGS, Router
from core.gestures import DEFAULT_BINDINGS


def test_page_lists_bindings_and_state():
    html = gesture_help.page("desktop", MODE_BINDINGS["desktop"], DEFAULT_BINDINGS, False)
    assert "Let go to click" in html and "Right click" in html
    assert "OFF" in html and "Scroll" in html
    assert "Air mouse on or off" in html


def test_page_for_inventor_has_drawing():
    html = gesture_help.page("inventor", MODE_BINDINGS["inventor"], DEFAULT_BINDINGS, True)
    assert "Turns the model" in html and "rectangle" in html and "Undo" not in html
    assert "fist" not in html.lower() and "palm" not in html.lower()


class FakeMouse:
    def __init__(self):
        self.moves = []
        self.log = []
        self.down = False

    def move(self, x, y):
        self.moves.append((round(x, 3), round(y, 3)))
        self.log.append("move")

    def press(self, d):
        if d != self.down:
            self.down = d
            self.log.append("down" if d else "up")

    def right_click(self):
        pass

    def wheel(self, a):
        pass


def test_cursor_stays_put_while_pinched_and_the_button_waits_for_a_drag():
    r = Router(mouse=FakeMouse(), mode="desktop", sticky=True, air_mouse=True)
    t = feed_run(r, [still(0.0)] * 4)
    t = feed_run(r, [still(1.0)] * 4, t)
    before = len(r.mouse.moves)
    assert not r.mouse.down
    t = feed_run(r, [still(1.0, cx=0.5 + 0.004 * i) for i in range(1, 5)], t)
    assert len(r.mouse.moves) == before and not r.mouse.down
    t = feed_run(r, [still(1.0, cx=0.5 + 0.04 * i) for i in range(1, 8)], t)
    assert r.mouse.down
    feed_run(r, [still(0.0, cx=0.8)] * 4, t)
    assert not r.mouse.down and r.mouse.log.count("down") == 1 and r.mouse.log[-2:].count("up") == 1


def test_losing_the_hand_before_a_drag_clicks_nothing():
    r = Router(mouse=FakeMouse(), mode="desktop", sticky=True, air_mouse=True)
    t = feed_run(r, [still(0.0)] * 4)
    t = feed_run(r, [still(1.0)] * 5, t)
    feed_run(r, [None] * 10, t)
    assert "down" not in r.mouse.log and "up" not in r.mouse.log


def test_losing_the_hand_mid_drag_lets_the_button_up():
    r = Router(mouse=FakeMouse(), mode="desktop", sticky=True, air_mouse=True)
    t = feed_run(r, [still(0.0)] * 4)
    t = feed_run(r, [still(1.0)] * 4, t)
    t = feed_run(r, [still(1.0, cx=0.5 + 0.04 * i) for i in range(1, 8)], t)
    assert r.mouse.down
    feed_run(r, [None] * 10, t)
    assert not r.mouse.down


import pytest

from core.basics import answers, match as basics_match


@pytest.mark.parametrize("said", ["objasni gestove", "Objasni mi gestove", "pokaži gestove", "pomoć", "Pomoć oko gestova",
                                   "explain gestures", "help", "help with gestures", "show me the gestures",
                                   "kako se koriste gestovi", "objasni pokrete"])
def test_the_explicit_command_is_matched_without_a_model(said):
    hit = basics_match.match(said)
    assert hit is not None and hit.name == "gesture_help" and hit.kind == basics_match.ACT
    assert answers.tool_call(hit) == ("gesture_mode", {"help": True})


@pytest.mark.parametrize("said", ["pomoć mi oko mejla", "help me write an email", "ruke na desktop", "otvori gestove u fajlu",
                                   "koliko je sati", "uključi vazdušni miš", "objasni mi kvantnu fiziku"])
def test_nothing_else_opens_the_gestures_page(said):
    hit = basics_match.match(said)
    assert hit is None or hit.name != "gesture_help"


def test_the_page_is_serbian_ekavian_and_matches_the_new_behaviour():
    sr = gesture_help.page("hud", MODE_BINDINGS["hud"], DEFAULT_BINDINGS, True, serbian=True)
    assert "Sada:" in sr and "Pusti prste" in sr and "označenu stavku" in sr and "vazdušni miš" in sr
    assert "Hold" not in sr and "Pinch" not in sr
    sr = gesture_help.page("desktop", MODE_BINDINGS["desktop"], DEFAULT_BINDINGS, False, serbian=True)
    assert "Kad pustiš, to je klik" in sr and "ISKLJUČEN" in sr
    en = gesture_help.page("desktop", MODE_BINDINGS["desktop"], DEFAULT_BINDINGS, False)
    assert "Let go to click" in en


def test_the_page_closes_by_itself_only_if_it_is_still_the_one_shown(monkeypatch):
    from gui import web_hud
    from core.hud_state import STATE

    web_hud.show_doc("Gestures", tag="G", html="<p>x</p>")
    doc_id = web_hud._LAST["doc"]["id"]
    web_hud.show_doc("Something else", text="y")
    gesture_help._close_if_still(doc_id)
    assert STATE.get("doc") and STATE.get("doc")["title"] == "Something else"
    gesture_help._close_if_still(web_hud._LAST["doc"]["id"])
    assert not STATE.get("doc")


def test_the_close_delay_comes_from_the_config_and_survives_a_bad_file(tmp_path, monkeypatch):
    assert gesture_help.close_after_s() == 45.0
    bad = tmp_path / "x.yaml"
    bad.write_text("close_after_s: 0\n", encoding="utf-8")
    monkeypatch.setattr(gesture_help, "CONFIG_PATH", bad)
    assert gesture_help.close_after_s() == gesture_help.DEFAULT_CLOSE_AFTER_S
    bad.write_text("close_after_s: 12\n", encoding="utf-8")
    assert gesture_help.close_after_s() == 12.0
    monkeypatch.setattr(gesture_help, "CONFIG_PATH", tmp_path / "missing.yaml")
    assert gesture_help.close_after_s() == gesture_help.DEFAULT_CLOSE_AFTER_S


def test_nothing_shows_the_page_unasked():
    import inspect
    import main
    import plugins.gesture_mode as gm_plugin

    assert "gesture_help" not in inspect.getsource(main)
    src = inspect.getsource(gm_plugin.run)
    assert src.count("gesture_help.show()") == 1 and "once=True" not in src
    assert "only when explicitly asked" in gm_plugin.PLUGIN["description"]

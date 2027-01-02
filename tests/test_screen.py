import pytest

from core import screen
from core.hud_state import STATE


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setattr(screen, "_providers", {})
    monkeypatch.setattr(screen, "before_show", [])
    monkeypatch.setattr(screen, "LAST", {})
    yield screen
    STATE.update(doc=None)


def test_nothing_is_called_shown_without_a_window(window):
    with pytest.raises(RuntimeError, match="not open"):
        screen.show_doc("T", text="x")
    assert not screen.LAST


def test_an_unknown_window_feature_is_named(window):
    with pytest.raises(RuntimeError, match="'part'"):
        screen.call("part")


def test_the_screen_is_cleared_before_a_document(window):
    order = []
    screen.provide("x", lambda value: order.append(value))
    screen.before_show.append(lambda: order.append(STATE.get("doc")))
    screen.show_doc("T", text="x")
    screen.call("x", "done")
    assert order == [None, "done"] and STATE.get("doc")["title"] == "T"
    assert screen.close_doc() and not screen.close_doc()


def test_the_window_offers_what_core_asks_for():
    pytest.importorskip("PyQt6")
    from core import code_tv, hud_mirror
    from gui import web_hud

    assert {"builtin", "part"} <= set(screen._providers) and screen.before_show
    assert web_hud._LAST is screen.LAST
    assert hud_mirror.code_source() == (code_tv.BOARD, code_tv.CAMERA)

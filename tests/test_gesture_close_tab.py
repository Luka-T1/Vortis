from core import gesture_modes as gm


class Keys:
    def __init__(self):
        self.sent = []

    def keys(self, codes):
        self.sent.append(codes)


def router(window=(1, "chrome.exe", "Docs - Google Chrome")):
    r = gm.Router(mode="desktop", air_mouse=True, mouse=Keys())
    state = {"window": window}
    r.front = lambda: state["window"]
    return r, state


def test_needs_both_steps():
    r, _ = router()
    assert not r._close_tab(True, now=10.0)
    assert not r._close_tab(False, now=11.0)
    assert r.mouse.sent == []
    assert r._close_tab(True, now=12.0)
    assert r.mouse.sent == [gm.CLOSE_TAB_KEYS]
    assert not r._close_tab(True, now=13.0)


def test_too_late_or_another_window_is_refused():
    r, state = router()
    r._close_tab(False, now=10.0)
    assert not r._close_tab(True, now=20.0)
    r._close_tab(False, now=30.0)
    state["window"] = (2, "code.exe", "main.py")
    assert not r._close_tab(True, now=31.0)
    assert r.mouse.sent == []


def test_off_without_air_mouse_or_in_a_messaging_app():
    r, _ = router()
    r.air_mouse = False
    r._close_tab(False, now=1.0)
    assert not r._close_tab(True, now=2.0)
    r, _ = router((3, "WhatsApp.exe", "WhatsApp"))
    r._close_tab(False, now=1.0)
    assert not r._close_tab(True, now=2.0)
    assert r.mouse.sent == []


def test_another_desktop_gesture_cancels_the_question():
    r, _ = router()
    r._close_tab(False, now=1.0)
    r.desktop_action("desk_back")
    r.mouse.sent.clear()
    assert not r._close_tab(True, now=2.0)
    assert r.mouse.sent == []


def test_thumbs_are_bound_only_on_the_desktop():
    assert gm.MODE_BINDINGS["desktop"]["thumb_down"] == "desk_close_tab"
    assert gm.MODE_BINDINGS["desktop"]["thumb_up"] == "desk_close_yes"
    assert "desk_close_tab" not in gm.MODE_BINDINGS["hud"].values()

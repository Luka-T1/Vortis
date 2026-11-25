import pytest

from core.hud_state import STATE

web_hud = pytest.importorskip("gui.web_hud")


@pytest.fixture
def calls(monkeypatch):
    log = []
    monkeypatch.setattr(web_hud, "_send", lambda target: log.append(("send", target)))
    monkeypatch.setattr(web_hud, "_tv", lambda: log.append(("tv",)))
    monkeypatch.setattr(web_hud, "_phone", lambda win, card: log.append(("phone", card)))
    monkeypatch.setattr(web_hud, "DROP_HANDLERS", {})
    return log


def test_part_exports_and_shows(calls):
    for target in ("tv", "stl", "step"):
        web_hud._drop(None, "holo", target)
    assert calls == [("send", "tv"), ("send", "stl"), ("send", "step")]


def test_other_cards_only_go_to_the_tv_or_phone(calls):
    web_hud._drop(None, "doc", "tv")
    web_hud._drop(None, "list", "phone")
    web_hud._drop(None, "holo", "phone")
    assert calls == [("tv",), ("phone", "list"), ("phone", "holo")]


def test_unknown_drop_says_so(calls):
    web_hud._drop(None, "doc", "stl")
    web_hud._drop(None, "holo", "card:doc")
    assert calls == []
    assert STATE.get("toast")["text"] == "NO ACTION FOR THIS DROP"


def test_handlers_override_defaults(calls):
    seen = []
    web_hud.DROP_HANDLERS[("holo", "tv")] = lambda win, card: seen.append(("exact", card))
    web_hud.DROP_HANDLERS[("*", "phone")] = lambda win, card: seen.append(("any", card))
    web_hud.DROP_HANDLERS[("doc", "card:holo")] = lambda win, card: seen.append(("pair", card))
    web_hud._drop(None, "holo", "tv")
    web_hud._drop(None, "doc", "phone")
    web_hud._drop(None, "doc", "card:holo")
    assert seen == [("exact", "holo"), ("any", "doc"), ("pair", "doc")]
    assert calls == []


def test_failing_handler_does_not_raise(calls):
    def boom(win, card):
        raise RuntimeError("nope")

    web_hud.DROP_HANDLERS[("*", "tv")] = boom
    web_hud._drop(None, "holo", "tv")
    assert "nope" in STATE.get("toast")["text"]

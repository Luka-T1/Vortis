import sys
from types import SimpleNamespace as NS

import pytest

from core import screenact, screenview
from core.operate import tools

KEYS = {"ctrl", "shift", "alt", "tab", "enter", "down", "up", "left", "right", "pagedown", "pageup", "printscreen", "capslock",
        "space", "winleft", "+", "-", "s", "n", "command", "esc"}


@pytest.fixture
def sent(monkeypatch):
    out = []
    monkeypatch.setattr(screenact, "pyautogui", NS(
        isValidKey=KEYS.__contains__, press=lambda k: out.append([k]), hotkey=lambda *k, interval=0: out.append(list(k)),
        write=lambda text, interval=0: out.append(text)))
    monkeypatch.setattr(screenact, "available", lambda: (True, ""))
    monkeypatch.setattr(screenact, "_self_has_keyboard", lambda: False)
    monkeypatch.setattr(screenact, "_front_sends", lambda: "")
    monkeypatch.setattr(screenact, "_above_us", lambda: False)
    monkeypatch.setattr(screenact, "_chord_windows", lambda parts: False)
    monkeypatch.setattr(screenact, "_paste", lambda text: out.append(text))
    for name in ("_type_windows", "_type_mac", "_type_linux"):
        monkeypatch.setattr(screenact, name, lambda text: out.append(text))
    monkeypatch.setattr(screenact, "_OS", "windows")
    monkeypatch.setattr(screenact.time, "sleep", lambda s: None)
    return out


@pytest.mark.parametrize("keys, pressed", [
    ("ctrl++", ["ctrl", "+"]), ("ctrl + +", ["ctrl", "+"]), ("ctrl+plus", ["ctrl", "+"]), ("+", ["+"]),
    ("ctrl+minus", ["ctrl", "-"]), ("page down", ["pagedown"]), ("Ctrl+Page Up", ["ctrl", "pageup"]),
    ("print screen", ["printscreen"]), ("caps lock", ["capslock"]), ("down arrow", ["down"]), ("shift+arrow left", ["shift", "left"]),
    ("ctrl+s", ["ctrl", "s"]), ("ctrl shift n", ["ctrl", "shift", "n"]), ("win left", ["winleft", "left"]), ("escape", ["esc"])])
def test_key_names_reach_the_keyboard_whole(sent, keys, pressed):
    tools.screen_key({"keys": keys})
    assert sent == [pressed]


def test_an_unknown_key_is_an_error_and_nothing_is_pressed(sent):
    act = screenact.press("ctrl+foo")
    assert not act.ok and "foo" in act.error and sent == []


def test_nothing_is_typed_into_a_focused_password_field(sent, monkeypatch):
    monkeypatch.setattr(screenview, "focused_is_secret", lambda: True, raising=False)
    act = screenact.type_text("hunter2")
    assert not act.ok and "password" in act.error and sent == []
    assert screenact._deliver_text("hunter2")[1] == screenact.SECRET_FIELD and sent == []


def test_ordinary_fields_are_still_typed_into(sent, monkeypatch):
    monkeypatch.setattr(screenview, "focused_is_secret", lambda: False, raising=False)
    assert screenact.type_text("hello").ok and sent == ["hello"]


def test_a_field_that_turns_secret_stops_the_clipboard_route(sent, monkeypatch):
    asked = iter([False, True])
    monkeypatch.setattr(screenview, "focused_is_secret", lambda: next(asked), raising=False)
    monkeypatch.setattr(screenact, "_type_windows", lambda text: "no route")
    assert not screenact.type_text("hello").ok and sent == []


@pytest.mark.parametrize("element, secret", [(NS(CurrentIsPassword=1), True), (NS(CurrentIsPassword=0), False), (None, False)])
def test_the_platform_says_which_field_is_secret(monkeypatch, element, secret):
    monkeypatch.setattr(screenview, "_OS", "windows")
    monkeypatch.setattr(screenview, "_HAS_PYWINAUTO", True)
    monkeypatch.setitem(sys.modules, "pywinauto.uia_defines", NS(IUIA=lambda: NS(iuia=NS(GetFocusedElement=lambda: element))))
    assert screenview.focused_is_secret() is secret


@pytest.mark.parametrize("name, func", [
    ("computer_control", "_type"), ("computer_control", "_smart_type"),
    ("computer_control", "_clipboard_paste"), ("computer_settings", "type_text")])
def test_no_typing_route_touches_a_password_field(monkeypatch, name, func):
    import importlib
    from unittest.mock import MagicMock

    from core import screenview

    mod = importlib.import_module(f"actions.{name}")
    hands, board = MagicMock(), MagicMock()
    monkeypatch.setattr(mod, "pyautogui", hands, raising=False)
    monkeypatch.setattr(mod, "pyperclip", board, raising=False)
    monkeypatch.setattr(screenview, "focused_is_secret", lambda: True)
    with pytest.raises(RuntimeError, match="password"):
        getattr(mod, func)("a text longer than twenty characters")
    assert not hands.mock_calls and not board.mock_calls

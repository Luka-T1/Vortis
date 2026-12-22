import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from actions import browser_control, computer_control, computer_settings
from core import screenact, send_guard


class Trap:
    def __getattr__(self, name):
        raise AssertionError(f"real input was reached: {name}")


@pytest.fixture(autouse=True)
def switch_off(monkeypatch):
    monkeypatch.setenv("VORTIS_SEND_ENABLED", "0")
    monkeypatch.setattr(computer_control, "pyautogui", Trap(), raising=False)
    monkeypatch.setattr(computer_settings, "pyautogui", Trap(), raising=False)


@pytest.mark.parametrize("action", sorted(computer_control.HANDS))
def test_computer_control_never_types_or_clicks(action):
    said = computer_control.computer_control({"action": action, "text": "brief", "keys": "enter", "x": 1, "y": 1})
    assert said.startswith("Blokirano")


@pytest.mark.parametrize("action", ["type_text", "type", "write", "press_key", "enter", "paste"])
def test_computer_settings_never_types(action):
    assert computer_settings.computer_settings({"action": action, "text": "brief", "value": "enter"}).startswith("Blokirano")


@pytest.mark.parametrize("action", ["click", "type", "fill_form", "smart_click", "smart_type", "press"])
def test_browser_never_types_or_clicks(action):
    assert browser_control.browser_control({"action": action, "text": "brief"}).startswith("Blokirano")


def test_screen_hands_are_refused():
    ok, why = screenact._permitted()
    assert not ok and why.startswith("Blokirano")


def test_switch_on_lifts_the_block(monkeypatch):
    monkeypatch.setenv("VORTIS_SEND_ENABLED", "1")
    assert send_guard.hands_reason() == ""


@pytest.mark.parametrize("process", ["Code.exe", "cursor.exe", "WindowsTerminal.exe", "powershell", "cmd.exe"])
def test_editor_and_terminal_are_allowed(process):
    assert send_guard.hands_window_allowed(process, "main.py")
    assert send_guard.hands_reason(windows=[(process.lower(), "main.py")]) == ""


@pytest.mark.parametrize("process,title", [("whatsapp.exe", "WhatsApp"), ("chrome.exe", "Inbox"),
                                           ("code.exe", "WhatsApp Web"), ("explorer.exe", ""),
                                           ("", ""), ("python.exe", "Vortis")])
def test_messaging_and_other_apps_stay_blocked(process, title):
    assert not send_guard.hands_window_allowed(process, title)
    assert send_guard.hands_reason(windows=[(process, title)]).startswith("Blokirano")


def test_click_into_a_chat_behind_the_editor_is_blocked():
    assert send_guard.hands_reason(windows=[("code.exe", "x"), ("whatsapp.exe", "whatsapp")]).startswith("Blokirano")


def test_unreadable_window_is_blocked():
    assert send_guard.hands_reason(windows=[]).startswith("Blokirano")


def test_live_editor_check_uses_click_point(monkeypatch):
    seen = {}

    def fake(point=None):
        seen["point"] = point
        return [("code.exe", "a.py"), ("code.exe", "a.py")]

    monkeypatch.setattr(send_guard, "under_test", lambda: False)
    monkeypatch.setattr(send_guard, "windows_touched", fake)
    assert send_guard.hands_reason((5, 6)) == ""
    assert seen["point"] == (5, 6)


def test_browser_and_screen_stay_blocked_even_over_an_editor(monkeypatch):
    monkeypatch.setattr(send_guard, "under_test", lambda: False)
    monkeypatch.setattr(send_guard, "windows_touched", lambda point=None: [("code.exe", "a.py")])
    assert browser_control.browser_control({"action": "type", "text": "x"}).startswith("Blokirano")
    assert screenact._permitted()[1].startswith("Blokirano")

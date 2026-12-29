"""The air mouse goes through the same send switch as every other hand of Vortis:
with sending off, it never presses or right-clicks in a messaging app."""
import pytest

from core import gesture_modes as gm
from core import send_guard


@pytest.fixture(autouse=True)
def sending_off(monkeypatch):
    monkeypatch.setenv(send_guard.FLAG, "0")


def mouse(front, under=None):
    seen = []
    sink = lambda kind, *a: seen.append((kind, *a))
    return gm.Mouse(probe=lambda: [front] + ([under] if under else []), sink=sink), seen


@pytest.mark.parametrize("front", [("whatsapp.exe", "whatsapp"), ("telegram.exe", "telegram desktop"),
                                   ("discord.exe", "general - discord"), ("chrome.exe", "whatsapp web - google chrome"),
                                   ("msedge.exe", "(3) messenger")])
def test_a_press_in_a_messaging_app_is_refused(front):
    m, seen = mouse(front)
    m.press(True)
    m.right_click()
    assert not m.down and m.refused
    assert [e for e in seen if e[0] in ("press", "right_click")] == []


def test_a_messaging_app_under_the_cursor_counts_even_when_another_is_in_front():
    m, seen = mouse(("code.exe", "vortis"), ("whatsapp.exe", "whatsapp"))
    m.press(True)
    assert not m.down and seen == []


def test_other_apps_click_normally_and_moving_is_never_blocked():
    m, seen = mouse(("explorer.exe", "files"))
    m.move(0.5, 0.5)
    m.press(True)
    m.press(False)
    assert [e[0] for e in seen] == ["move", "press", "press"]
    m2, seen2 = mouse(("whatsapp.exe", "whatsapp"))
    m2.move(0.5, 0.5)
    m2.wheel(120)
    assert [e[0] for e in seen2] == ["move", "wheel"]


@pytest.mark.parametrize("front", [("whatsapp.exe", "whatsapp"), ("chrome.exe", "inbox - gmail - google chrome")])
def test_sending_on_does_not_lift_the_block(monkeypatch, front):
    monkeypatch.setenv(send_guard.FLAG, "1")
    m, seen = mouse(front)
    m.press(True)
    m.right_click()
    assert not m.down and m.refused and seen == []


def test_a_probe_that_fails_blocks_while_sending_is_off():
    m = gm.Mouse(probe=lambda: 1 / 0, sink=lambda *a: None)
    m.press(True)
    assert not m.down and m.refused


def test_the_real_mouse_never_moves_under_pytest():
    m = gm.Mouse(probe=lambda: [])
    m.press(True)
    m.move(0.5, 0.5)
    m.right_click()
    m.press(False)

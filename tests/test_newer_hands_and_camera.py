"""Newer clicks, typing check, screen reading and camera opening."""
from __future__ import annotations

import numpy as np
import pytest

from actions import computer_control as cc
from core import cameras, screenact, screenview, webcam


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    monkeypatch.setattr(cc.time, "sleep", lambda s: None)


def test_typed_text_is_confirmed_without_repeating_the_field():
    out = cc._arrived("Hello  World", "", value=lambda: "secret hello world tail")
    assert "confirmed" in out and "secret" not in out


def test_text_that_did_not_arrive_is_a_failure():
    assert "FAILED" in cc._arrived("hello", "old", value=lambda: "old")


def test_a_field_that_cannot_be_read_is_unverified():
    assert "unverified" in cc._arrived("hello", None, value=lambda: None)
    assert "unverified" in cc._arrived("12345", "", value=lambda: "12-345")


def test_only_modifiers_are_held():
    assert cc._held("ctrl+shift") == ("ctrl", "shift") and cc._held("enter") == () and cc._held(None) == ()


class Mouse:
    def __init__(self, fail=False):
        self.log, self.fail, self.at = [], fail, (0, 0)

    def moveTo(self, x, y, duration=0):
        self.at = (x, y)

    def position(self):
        return self.at

    def keyDown(self, k):
        self.log.append(("down", k))

    def keyUp(self, k):
        self.log.append(("up", k))

    def click(self, **kw):
        self.log.append("click")
        if self.fail:
            raise RuntimeError("no")


@pytest.mark.parametrize("fail", [False, True])
def test_held_keys_always_come_up(monkeypatch, fail):
    mouse = Mouse(fail)
    monkeypatch.setattr(screenact, "pyautogui", mouse)
    monkeypatch.setattr(screenact, "_OS", "linux")
    monkeypatch.setattr(screenact, "available", lambda: (True, ""))
    monkeypatch.setattr(screenact, "_resolve", lambda t, a, **k: (t, None))
    monkeypatch.setattr(screenact, "_lands_on_self", lambda x, y: False)
    monkeypatch.setattr(screenact, "_above_us", lambda p=None: False)
    act = screenact.click(screenact.Point(50, 60), hold=("ctrl",))
    assert act.ok is not fail
    assert mouse.log == [("down", "ctrl"), "click", ("up", "ctrl")]


def test_an_administrator_window_is_refused(monkeypatch):
    mouse = Mouse()
    monkeypatch.setattr(screenact, "pyautogui", mouse)
    monkeypatch.setattr(screenact, "available", lambda: (True, ""))
    monkeypatch.setattr(screenact, "_resolve", lambda t, a, **k: (t, None))
    monkeypatch.setattr(screenact, "_lands_on_self", lambda x, y: False)
    monkeypatch.setattr(screenview, "window_pid_at", lambda x, y: 77)
    monkeypatch.setattr(screenview, "outranks_us", lambda pid: pid == 77)
    act = screenact.click(screenact.Point(5, 6))
    assert not act.ok and "administrator" in act.error and mouse.log == []


def test_windows_are_not_minimized_when_hands_are_blocked(monkeypatch):
    monkeypatch.setattr(screenact, "_OS", "windows")
    monkeypatch.setattr(screenact, "_hands_block", lambda *a, **k: "blocked")
    assert screenact.minimize_window_at(1, 1) is False


def test_a_partial_scan_is_kept(monkeypatch):
    els = [screenview.Element(eid=i, role=screenview.ROLE_BUTTON, value="", name=f"b{i}", left=0, top=i * 30, width=80, height=24)
           for i in range(12)]

    def scan(*a):
        raise screenview.PartialScan(els)

    monkeypatch.setattr(screenview, "_OS", "windows")
    monkeypatch.setattr(screenview, "_HAS_PYWINAUTO", True)
    monkeypatch.setattr(screenview, "ensure_per_monitor_dpi", lambda: None)
    monkeypatch.setattr(screenview, "_physical_to_logical", lambda: 1.0)
    monkeypatch.setattr(screenview, "_logical_screen", lambda: (0, 0, 1920, 1080))
    monkeypatch.setattr(screenview, "_foreground", lambda: ("x.exe", "X", 5, 9))
    monkeypatch.setattr(screenview, "all_windows", lambda: [])
    monkeypatch.setattr(screenview, "_foreground_rect", lambda *a: (0, 0, 900, 700))
    monkeypatch.setattr(screenview, "_is_own_window", lambda pid: False)
    monkeypatch.setattr(screenview, "_scan_windows", scan)
    view = screenview.look(allow_ocr=False)
    assert len(view.elements) == 12 and not view.degraded and "part way" in view.reason


class Cam:
    def __init__(self, width):
        self.width, self.released = width, False

    def read(self):
        return True, np.zeros((360, self.width, 3), np.uint8)

    def release(self):
        self.released = True


@pytest.mark.parametrize("width,kept", [(640, True), (1280, False)])
def test_fast_camera_is_used_unless_its_picture_is_too_big(monkeypatch, width, kept):
    cam = Cam(width)
    monkeypatch.setattr(webcam, "_index", lambda: 0)
    monkeypatch.setattr(cameras, "open_fast", lambda i, want: cam)
    assert (webcam._fast() is cam) is kept and cam.released is not kept


def test_fast_camera_can_be_switched_off(monkeypatch):
    from memory import config_manager as cm

    monkeypatch.setattr(cm, "load_api_keys", lambda: {"camera_fast": False})
    monkeypatch.setattr(cameras, "open_fast", lambda *a: pytest.fail("opened"))
    assert webcam._fast() is None


def test_a_frozen_picture_is_noticed_once_in_a_while():
    still, same = webcam._Still(), np.ones((90, 90, 3), np.uint8)
    assert not still.frozen(same, 0.0) and not still.frozen(same, 1.0)
    assert still.frozen(same, 3.0)
    assert not still.frozen(same, 3.1) and not still.frozen(same, 9.0)
    assert still.frozen(same, 40.0)

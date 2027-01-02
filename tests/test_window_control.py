"""window_control: the offline contract always, and (opt-in) every action on a
real window the test makes itself - a small tkinter window with a random
title - read back from Windows, then closed. The live part never names an app
the user may have open.

    VORTIS_LIVE_WINDOW_TESTS=1 python -m pytest -q tests/test_window_control.py

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import uuid
from pathlib import Path

import pytest

from actions import window_control as W
from core import windowing


# ── offline: no window needed ────────────────────────────────────────────────

def test_unknown_action_lists_the_real_ones():
    r = W.window_control({"action": "fly"})
    assert r.startswith("status=failed")
    assert "move_to_monitor" in r and "snap_left" in r


def test_empty_parameters_never_raise():
    assert W.window_control({}).startswith("status=failed")
    assert W.window_control(None).startswith("status=failed")


def test_tool_declaration_is_complete():
    t = W.TOOL
    assert t["name"] == "window_control" and t["handler"] is W.window_control
    assert set(t["parameters"]["properties"]["action"]["enum"]) == set(W._ACTIONS)
    assert t["parameters"]["required"] == ["action"]


@pytest.mark.skipif(sys.platform != "win32", reason="Windows window manager")
def test_app_with_no_window_is_reported_not_pretended():
    r = W.window_control({"action": "minimize", "app": "no-such-app-" + uuid.uuid4().hex[:6]})
    assert r.startswith("status=failed") and "no open window" in r


@pytest.mark.skipif(sys.platform != "win32", reason="Windows window manager")
def test_never_offers_the_assistants_own_windows():
    from core import appidentity
    own = appidentity.own_pids()
    offered = windowing._windows_of("") + windowing._windows_of("python") + windowing._windows_of("terminal")
    assert all(x["pid"] not in own for x in offered)


def test_computer_settings_window_actions_go_to_window_control(monkeypatch):
    import actions.computer_settings as cs
    seen = []
    monkeypatch.setattr(cs, "_OS", "Windows")
    monkeypatch.setattr(W, "window_control", lambda p, *a, **k: seen.append(p) or "status=done")
    r = cs.computer_settings({"action": "snap_left", "app": "Opera"})
    assert r == "status=done"
    assert seen == [{"action": "snap_left", "app": "Opera"}]


def test_close_others_asks_first_and_closes_nothing(monkeypatch):
    if sys.platform != "win32":
        pytest.skip("Windows only")
    from core import confirm, taskbar
    monkeypatch.setattr(taskbar, "taskbar_windows", lambda: [
        {"hwnd": 1, "pid": 999991, "process": "spotify.exe", "title": "Spotify", "product": "Spotify"},
        {"hwnd": 2, "pid": 999992, "process": "notepad.exe", "title": "notes", "product": "Notepad"},
    ])
    shown = []
    confirm.bind(lambda title, detail: shown.append((title, detail)), lambda: None)
    try:
        r = W.window_control({"action": "close_others", "keep": "Spotify"})
        assert "CONFIRMATION_PENDING" in r
        assert shown and shown[0][0].startswith("Close 1")
        assert "Notepad" in shown[0][1] and "kept: Spotify" in shown[0][1]
    finally:
        confirm.resolve(False)


# ── live: a real window, opt-in ──────────────────────────────────────────────

LIVE = sys.platform == "win32" and os.environ.get("VORTIS_LIVE_WINDOW_TESTS") == "1"


@pytest.mark.skipif(not LIVE, reason="set VORTIS_LIVE_WINDOW_TESTS=1 on Windows")
def test_every_action_on_a_real_window(tmp_path):
    import psutil

    title = f"VortisWindowTest {uuid.uuid4().hex[:10]}"
    script = tmp_path / "test_window.pyw"
    script.write_text(
        "import tkinter as tk, sys\n"
        "r = tk.Tk(); r.title(sys.argv[1]); r.geometry('640x420+120+120')\n"
        "tk.Label(r, text='window_control test - closes by itself').pack(expand=True)\n"
        "r.after(90000, r.destroy); r.mainloop()\n", encoding="utf-8")
    pyw = Path(sys.executable).with_name("pythonw.exe")
    # Through `start`, so it is not a child of this process: the tool never
    # acts on its own process tree, and a child would be part of it.
    subprocess.run(["cmd", "/c", "start", "", str(pyw if pyw.exists() else sys.executable),
                    str(script), title], check=False)

    def mine():
        return [r for r in windowing._windows_of(title) if r.get("title") == title]

    rows = []
    for _ in range(60):
        time.sleep(0.25)
        rows = mine()
        if rows:
            break
    if not rows:
        pytest.skip("the test window did not appear")
    h, pid = rows[0]["hwnd"], rows[0]["pid"]

    def do(**p):
        return W.window_control({"app": title, **p})

    # Read back in physical pixels, as the tool measures.
    dpi = windowing.dpi_aware()
    dpi.__enter__()
    try:
        assert len(windowing._windows_of(title)) == 1
        r = do(action="minimize")
        assert r.startswith("status=done") and W._user32.IsIconic(h), r
        r = do(action="restore")
        assert r.startswith("status=done") and not W._user32.IsIconic(h) and not W._user32.IsZoomed(h), r
        r = do(action="maximize")
        assert r.startswith("status=done") and W._user32.IsZoomed(h), r

        work = windowing._work_area(h)
        mid = (work[0] + work[2]) // 2
        r = do(action="snap_left")
        ml, mt, mr, mb = windowing._frame_margins(h)
        left, top, right, bottom = windowing._rect(h)
        assert r.startswith("status=done"), r
        assert abs(left + ml - work[0]) <= 8 and abs(right - mr - mid) <= 8
        assert abs(top + mt - work[1]) <= 8 and abs(bottom - mb - work[3]) <= 8

        r = do(action="snap_right")
        ml, mt, mr, mb = windowing._frame_margins(h)
        left, top, right, bottom = windowing._rect(h)
        assert r.startswith("status=done"), r
        assert abs(left + ml - mid) <= 8 and abs(right - mr - work[2]) <= 8

        r = do(action="focus")
        assert r.startswith("status=done") and int(W._user32.GetForegroundWindow()) == int(h), r

        # Moving to another monitor, also on a computer with one screen: a
        # second monitor is pretended to the right of the real one.
        real = windowing._monitors
        one = real()[0]
        fake = [one, (one[2], one[1], one[2] + (one[2] - one[0]), one[3])]
        windowing._monitors = lambda: fake
        try:
            do(action="restore")
            r = do(action="move_to_monitor", monitor="next")
            left, _t, right, _b = windowing._rect(h)
            assert r.startswith("status=done") and "monitor 2" in r and (left + right) // 2 >= fake[1][0], r
            r = do(action="move_to_monitor", monitor="1")
            left, _t, right, _b = windowing._rect(h)
            assert r.startswith("status=done") and (left + right) // 2 < fake[0][2], r
            assert "already on monitor 1" in do(action="move_to_monitor", monitor="1")
        finally:
            windowing._monitors = real
        assert do(action="move_to_monitor", monitor="7").startswith("status=failed")

        r = do(action="volume", value="20")
        assert r.startswith("status=failed") and "not playing any sound" in r, r
    finally:
        dpi.__exit__(None, None, None)
        try:
            psutil.Process(pid).terminate()
        except Exception:
            pass

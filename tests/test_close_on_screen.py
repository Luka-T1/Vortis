"""'Close the window' closes what is on the Vortis screen, whatever it is, and
never a Windows program; what the user asks for is always shown there."""
import sys
import threading
import time
from pathlib import Path

import pytest

from core import hud_views, last_utterance, result_view
from core.hud_state import STATE

HUD = Path(__file__).resolve().parents[1] / "gui" / "web_hud" / "hud.html"


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    def wipe():
        STATE.update(views=[], doc=None, card=None, holo=None, holo_desk=False, camera_backdrop=True)
        last_utterance.clear()
    wipe()
    monkeypatch.setattr(hud_views, "_closed_at", 0.0)
    yield
    wipe()
    STATE.update(camera_backdrop=False)


class Player:
    def __init__(self, *open_):
        self.open = list(open_)

    def close_overlay(self, everything=False, small=False):
        if small:
            return []
        gone = self.open if everything else self.open[:1]
        self.open = [] if everything else self.open[1:]
        return list(gone)


@pytest.mark.parametrize("said", [
    "Close the window.", "close the screen", "Close it", "Jarvis, close that please", "hide this",
    "close what you just showed me", "Close the window you just opened", "can you close the morning brief?",
    "okay, close the tab now", "close the picture", "get rid of that", "close what you showed me on the screen",
    "zatvori prozor", "zatvori to", "Jarvise, zatvori ekran", "skloni to sa ekrana", "zatvori to što si mi pokazao",
    "zatvori brifing", "затвори прозор",
])
def test_generic_close_is_understood(said):
    assert hud_views.wants_close(said) == "one"


@pytest.mark.parametrize("said", ["close everything", "close all windows", "zatvori sve", "hide everything please"])
def test_close_all_is_understood(said):
    assert hud_views.wants_close(said) == "all"


@pytest.mark.parametrize("said", [
    "", "close Spotify", "close the window in Chrome", "close the Chrome window", "close yourself",
    "how do I close a window", "zatvori Spotify", "zatvori prozor u Chrome-u", "don't close the window",
    "close the deal with him tomorrow", "show me the window", "zatvori se", "clear my schedule", "turn off the screen",
])
def test_other_sentences_are_left_alone(said):
    assert hud_views.wants_close(said) == ""


def test_the_newest_thing_closes_first_and_the_camera_screen_stays():
    hud_views.show("logger")
    STATE.update(holo={"open": True, "ver": 1})
    STATE.update(doc={"id": 1, "title": "Morning brief"})
    assert hud_views.close_front() == "Morning brief closed."
    assert STATE.get("doc") is None and STATE.get("holo")["open"] and STATE.get("views") == ["logger"]
    STATE.update(holo={"open": True, "ver": 2})          # only an update, it was already up
    hud_views.show("devices")
    assert hud_views.close_front() == "Devices closed."
    assert STATE.get("views") == ["logger"]
    assert hud_views.close_all().startswith("Closed:")
    assert STATE.newest_first() == []
    assert hud_views.close_front() == "" and STATE.get("camera_backdrop") is True


def test_a_redrawn_document_does_not_count_as_new():
    STATE.update(doc={"id": 1, "title": "Plot", "keep": True})
    hud_views.show("logger")
    STATE.update(doc={"id": 2, "title": "Plot", "keep": True})
    assert STATE.newest_first()[0] == "views"


def test_a_video_over_the_page_closes_before_the_page():
    STATE.update(doc={"id": 1, "title": "Report"})
    p = Player("The video")
    assert hud_views.close_front(p) == "The video closed." and STATE.get("doc")
    assert hud_views.close_front(p) == "Report closed."


def test_close_by_name():
    from plugins import hud_panels

    hud_views.show("logger")
    STATE.update(doc={"id": 1, "title": "Morning brief"}, holo={"open": True})
    assert "Morning brief closed" in hud_panels.run({"action": "close", "panel": "brief"})
    assert "Logger closed" in hud_panels.run({"action": "close", "panel": "logger"})
    assert "not open" in hud_panels.run({"action": "close", "panel": "document"})
    assert STATE.get("holo")["open"]
    assert "3D part closed" in hud_panels.run({"action": "close", "panel": ""})
    assert "Nothing is open" in hud_panels.run({"action": "close"})
    STATE.update(doc={"id": 2, "title": "X"})
    hud_views.show("tasks")
    hud_panels.run({"action": "close", "panel": "all"})
    assert STATE.newest_first() == []


@pytest.mark.parametrize("tool,args", [
    ("computer_settings", {"action": "close_window"}), ("computer_settings", {"description": "close this"}),
    ("computer_control", {"action": "close_app", "app_name": "window"}),
    ("computer_control", {"action": "hotkey", "keys": "alt+f4"}),
    ("browser_control", {"action": "close_tab"}), ("window_control", {"action": "minimize"}),
    ("computer_settings", {"action": "sleep_display"}), ("shutdown_jarvis", {}),
])
def test_a_windows_tool_closes_the_vortis_screen_instead(tool, args):
    STATE.update(doc={"id": 1, "title": "Morning brief"})
    heard = time.monotonic()
    out = hud_views.instead_of(tool, args, "close the window", heard)
    assert "Morning brief closed" in out and STATE.get("doc") is None
    STATE.update(doc={"id": 2, "title": "Other"})
    assert "Already closed" in hud_views.instead_of(tool, args, "close the window", heard)
    assert STATE.get("doc")["id"] == 2


def test_tools_run_normally_otherwise():
    assert hud_views.instead_of("computer_settings", {"action": "close_window"}, "close the window", 0.0) == ""
    STATE.update(doc={"id": 1, "title": "Morning brief"})
    assert hud_views.instead_of("computer_control", {"action": "close_app"}, "close Spotify", 0.0) == ""
    assert hud_views.instead_of("computer_settings", {"action": "volume_up"}, "close it", 0.0) == ""
    assert hud_views.instead_of("hud_panels", {"action": "close"}, "close it", 0.0) == ""
    assert STATE.get("doc")


def test_voice_close_without_any_tool_call():
    main = pytest.importorskip("main")
    app = main.JarvisLive.__new__(main.JarvisLive)
    app.ui = Player()
    STATE.update(doc={"id": 1, "title": "Morning brief"})
    app._close_if_asked("what is the weather", 0.0)
    app._close_if_asked("Close the window.", time.monotonic())
    for _ in range(100):
        if STATE.get("doc") is None:
            break
        time.sleep(0.01)
    assert STATE.get("doc") is None
    STATE.update(doc={"id": 2, "title": "Next"})
    app._close_if_asked("Close the window.", 0.0)        # a tool already closed it in this turn
    time.sleep(0.1)
    assert STATE.get("doc")["id"] == 2


def test_closing_is_not_mistaken_for_a_failed_show(monkeypatch):
    from core import verify

    retried, asked = [], []
    monkeypatch.setattr(verify, "visible", lambda what, timeout=40.0: (asked.append(what), (False, "gone"))[1])
    verify.after_show("a panel", None, retry=lambda: retried.append(1), delay=0.1)
    time.sleep(0.02)
    hud_views.note_closed()
    time.sleep(0.4)
    assert retried == [] and asked == []


# ── results are shown ───────────────────────────────────────────────────────

def test_spoken_only_results_reach_the_screen():
    shown = []
    ui = type("UI", (), {"show_content": lambda self, t, x: shown.append((t, x))})()
    facts = "Weather for Belgrade, from MET Norway.\nNOW: cloudy, 4°C.\nThe user asked about: now. Say it briefly."
    assert result_view.show("weather_report", {}, facts, ui)
    assert shown == [("Weather", "Weather for Belgrade, from MET Norway.\nNOW: cloudy, 4°C.")]
    assert result_view.show("system_status", {}, "{'cpu_percent': 5.0, 'cpu_temp_c': None}", ui)
    assert shown[-1] == ("System", "- cpu percent: 5.0")
    assert result_view.show("shopping_list", {"action": "list"}, "2 item(s) on the list: a, b.", ui)
    n = len(shown)
    assert not result_view.show("shopping_list", {"action": "add"}, "Added milk.", ui)
    assert not result_view.show("weather_report", {}, "status=failed action=weather_report", ui)
    assert not result_view.show("open_app", {}, "Started.", ui)
    assert len(shown) == n


# ── the real window and page ────────────────────────────────────────────────

def test_window_overlays_close_front_first():
    """The Qt side, on a stand-in window: dialogs, quiz, video, camera, in that order."""
    window = pytest.importorskip("gui.window")

    class W:
        def __init__(self, hidden=False):
            self.hidden = hidden

        def isHidden(self):
            return self.hidden

        def hide(self):
            self.hidden = True

        _do_close = hide

    class Stack:
        i = 1

        def currentIndex(self):
            return self.i

    class Win:
        _OVERLAYS, _SMALL = window.MainWindow._OVERLAYS, window.MainWindow._SMALL
        close_overlays = window.MainWindow.close_overlays
        web_hud = object()
        _video_on, _video_kind = True, "video"

        def __init__(self):
            self._remote_overlay, self._quiz_panel, self._cam_preview = W(), W(), W()
            self._hud_cam_stack = Stack()

        def _hide_quiz(self):
            self._quiz_panel.hide()

        def _on_video_close(self):
            self._video_on = False

        def stop_camera_stream(self):
            pass

        def _on_cam_stream(self, on):
            self._hud_cam_stack.i = 0

    w = Win()
    seen = [w.close_overlays()[0] for _ in range(4)]
    assert seen == ["The phone link", "The quiz", "The video", "The camera"]
    assert w.close_overlays() == [] and w.close_overlays(small=True) == ["The camera picture"]
    for attr, how, _ in window.MainWindow._OVERLAYS + window.MainWindow._SMALL:
        assert isinstance(attr, str) and isinstance(how, str)


def test_the_page_takes_the_document_down():
    sync = pytest.importorskip("playwright.sync_api")
    with sync.sync_playwright() as pw:
        try:
            browser = pw.chromium.launch()
        except Exception as e:
            pytest.skip(f"no browser: {e}")
        page = browser.new_page(viewport={"width": 1280, "height": 720})
        page.goto(HUD.as_uri())
        page.wait_for_function("window.VORTIS && window.VORTIS.push || window.VORTIS")
        STATE.update(doc={"id": 77, "title": "Morning brief", "tag": "", "text": "schedule", "html": "", "keep": False})
        push = "s => (window.VORTIS.apply || window.VORTIS.push || window.VORTIS.update)(JSON.parse(s))"
        page.evaluate(push, STATE.snapshot()[1])
        page.wait_for_function("document.getElementById('doc').classList.contains('on')")
        hud_views.close_front()
        page.evaluate(push, STATE.snapshot()[1])
        page.wait_for_function("getComputedStyle(document.getElementById('doc')).display === 'none'")
        browser.close()


def test_a_close_in_the_same_clock_tick_counts(monkeypatch):
    """Windows' monotonic clock moves in steps of about 16 ms."""
    monkeypatch.setattr(hud_views.time, "monotonic", lambda: 306.765)
    assert not hud_views.closed_since(306.765)
    hud_views.note_closed()
    assert hud_views.closed_since(306.765) and not hud_views.closed_since(306.781)

from __future__ import annotations

import sys

import pytest

import actions.open_app as O
from actions import window_control as W
from core import appwindow as A
from core import installed_apps as I
from core.basics import service


def row(hwnd, process, title="", product="", pid=None, minimized=False):
    return {"hwnd": hwnd, "pid": pid or hwnd * 10, "process": process, "title": title, "product": product,
            "minimized": minimized}


CODE = row(1, "Code.exe", "main.py - Visual Studio Code", "Visual Studio Code")
OPERA = row(2, "opera.exe", "Notepad download - Opera", "Opera GX Internet Browser")
STORE = row(3, "ApplicationFrameHost.exe", "Calculator")


class Screen:
    def __init__(self, monkeypatch, rows, front=0, obeys=True):
        self.rows, self.front, self.obeys, self.raised, self.clock = rows, front, obeys, [], 0.0
        self.brief = set()
        self.minimized = {r["hwnd"] for r in rows if r["minimized"]}
        monkeypatch.setattr(A, "supported", lambda: True)
        monkeypatch.setattr(A, "windows", lambda: list(self.rows))
        monkeypatch.setattr(A, "foreground", lambda: self.front)
        monkeypatch.setattr(A, "_brief", lambda hwnd: hwnd in self.brief)
        monkeypatch.setattr(A, "_exists", lambda hwnd: any(r["hwnd"] == hwnd for r in self.rows))
        monkeypatch.setattr(A, "_minimized", lambda hwnd: hwnd in self.minimized)
        monkeypatch.setattr(A, "_pid_of", lambda hwnd: next((r["pid"] for r in self.rows if r["hwnd"] == hwnd), 0))
        monkeypatch.setattr("core.screenview.is_own_pid", lambda pid: pid == 999)
        monkeypatch.setattr("core.appidentity.raise_hwnd", self.lift)
        monkeypatch.setattr(A.time, "monotonic", lambda: self.clock)
        monkeypatch.setattr(A.time, "sleep", self.sleep)
        monkeypatch.setattr(I, "_cache", (0.0, []))
        self.later = []

    def sleep(self, seconds):
        self.clock += seconds
        for at, change in list(self.later):
            if self.clock >= at:
                self.later.remove((at, change))
                change()

    def lift(self, hwnd):
        self.raised.append(hwnd)
        if self.obeys:
            self.front = hwnd
            self.minimized.discard(hwnd)
        return True


@pytest.mark.parametrize("asked,expected", [
    ("VS Code", 1), ("Visual Studio Code", 1), ("Opera", 2), ("Calculator", 3), ("Notepad", None), ("Studio Max", None)])
def test_a_window_is_found_by_the_program_not_by_a_browser_title(monkeypatch, asked, expected):
    Screen(monkeypatch, [CODE, OPERA, STORE])
    assert [r["hwnd"] for r in A.find([asked])] == ([expected] if expected else [])


def test_a_listed_neighbour_is_not_the_program_asked_for(monkeypatch):
    Screen(monkeypatch, [CODE])
    listed = [I.App(name=n, launch="", kind="appid") for n in ("Visual Studio", "Visual Studio Code")]
    monkeypatch.setattr(I, "_cache", (0.0, listed))
    assert A.find(["Visual Studio"]) == [] and A.find(["Visual Studio Code"]) == [CODE]


def test_success_is_read_back_not_assumed(monkeypatch):
    Screen(monkeypatch, [OPERA, CODE], front=2, obeys=False)
    assert A.show(["VS Code"]) == (A.BEHIND, CODE)
    screen = Screen(monkeypatch, [OPERA, CODE], front=2)
    assert A.show(["VS Code"]) == (A.FRONT, CODE) and screen.raised == [1]


def test_a_new_window_behind_is_brought_forward(monkeypatch):
    screen = Screen(monkeypatch, [OPERA], front=2)
    screen.later.append((1.0, lambda: screen.rows.append(CODE)))
    assert A.wait_for(["VS Code"], {2}, 2, 5.0) == (A.FRONT, CODE)


def test_the_user_is_not_pulled_away_from_a_program_they_moved_to(monkeypatch):
    screen = Screen(monkeypatch, [OPERA, STORE], front=2)

    def appear():
        screen.rows.append(CODE)
        screen.front = 3

    screen.later.append((1.0, appear))
    assert A.wait_for(["VS Code"], {2, 3}, 2, 5.0) == (A.BEHIND, CODE)
    assert screen.raised == [] and A.in_front() == "Calculator"


def test_no_window_is_said_to_be_missing(monkeypatch):
    Screen(monkeypatch, [OPERA], front=2)
    assert A.wait_for(["VS Code"], {2}, 2, 1.0) == (A.MISSING, None)


@pytest.fixture
def opening(monkeypatch):
    monkeypatch.setattr(O, "_SYSTEM", "Windows")
    monkeypatch.setattr(O, "_startable", lambda name: True)
    monkeypatch.setattr(O.installed_apps, "find", lambda name: None)
    monkeypatch.setattr(O.appidentity, "snapshot", lambda: set())
    monkeypatch.setattr(O.appidentity, "wait_for_launch", lambda *a, **k: None)
    monkeypatch.setitem(O._LAUNCHERS, "Windows", lambda name: True)
    said = []
    monkeypatch.setattr(O, "_say", lambda player, text: said.append(text))
    return said


def test_open_app_tells_what_is_in_front(monkeypatch, opening):
    Screen(monkeypatch, [OPERA, CODE], front=2, obeys=False)
    answer = O.open_app({"app_name": "VS Code"})
    assert "status=done" in answer and "in_front=false" in answer.lower() and "Opera GX" in answer
    assert "main.py" not in answer
    assert "nije u prvom planu" in service.opened("VS Code", answer) and "Opera GX" in service.opened("VS Code", answer)
    Screen(monkeypatch, [OPERA, CODE], front=2)
    assert "u prvom planu, ser" in service.opened("VS Code", O.open_app({"app_name": "VS Code"}))
    assert opening == []


def test_a_quick_launch_is_told_once(monkeypatch, opening):
    screen = Screen(monkeypatch, [OPERA], front=2)
    monkeypatch.setitem(O._LAUNCHERS, "Windows", lambda name: screen.rows.append(CODE) or True)
    answer = O.open_app({"app_name": "VS Code"})
    assert "status=done" in answer and "in_front=true" in answer.lower() and opening == []


def test_only_one_side_tells_the_ending():
    report = O._Report()
    assert report.wait(0.01) == ""
    assert report.finish("status=done") is False
    quick = O._Report()
    assert quick.finish("status=done") is True and quick.wait(0.01) == "status=done"


def test_a_slow_launch_reaches_the_user(opening):
    report = O._Report()
    report.wait(0.01)
    O._finish(None, report, "VS Code", "status=done action=open_app in_front=true")
    assert len(opening) == 1 and "in_front=true" in opening[0]


def test_a_launch_without_a_window_is_not_success(monkeypatch, opening):
    Screen(monkeypatch, [OPERA], front=2)
    answer = O.open_app({"app_name": "VS Code"})
    assert "status=unverified" in answer and "prozor nije pojavio" in service.opened("VS Code", answer)


def test_check_says_where_the_program_is(monkeypatch):
    screen = Screen(monkeypatch, [OPERA, CODE], front=2)
    behind = W.window_control({"action": "check", "app": "VS Code"}).lower()
    assert "window_open=true" in behind and "in_front=false" in behind and "opera gx" in behind
    screen.front = 1
    assert "in_front=true" in W.window_control({"action": "check", "app": "VS Code"}).lower()
    assert "window_open=false" in W.window_control({"action": "check", "app": "Spotify"}).lower()
    assert screen.raised == []


def test_a_program_with_a_sign_in_its_name_is_another_one(monkeypatch):
    plus = row(4, "notepad++.exe", "new 1 - Notepad++", "Notepad++")
    plain = row(5, "Notepad.exe", "Untitled - Notepad", "Notepad")
    Screen(monkeypatch, [plus, plain])
    assert A.find(["Notepad"]) == [plain] and A.find(["Notepad++"]) == [plus]


def test_a_web_app_is_not_the_browser(monkeypatch):
    app = row(4, "chrome.exe", "YouTube", "Google Chrome")
    page = row(5, "chrome.exe", "YouTube - Google Chrome", "Google Chrome")
    Screen(monkeypatch, [app, page])
    assert A.find(["Google Chrome"]) == [page] and A.find(["YouTube"]) == [app]


def test_a_new_browser_page_is_not_the_program_it_names(monkeypatch):
    page = row(4, "opera.exe", "Spotify - Web Player - Opera", "Opera GX Internet Browser")
    Screen(monkeypatch, [page])
    assert A.find(["Spotify"], before=set()) == []


def test_a_system_folder_window_answers_to_its_title(monkeypatch):
    panel = row(4, "explorer.exe", "Control Panel", "File Explorer")
    Screen(monkeypatch, [panel])
    assert A.find(["Control Panel"]) == [panel] and A.find(["File Explorer"]) == [panel]
    assert A.label(panel) == "File Explorer"


def test_an_older_window_the_launch_brought_forward_counts(monkeypatch):
    tool = row(4, "javaw.exe", "Minecraft Launcher", "Java Platform")
    screen = Screen(monkeypatch, [OPERA, tool], front=2)
    assert A.show(["Minecraft"]) == (A.MISSING, None)
    screen.later.append((1.0, lambda: setattr(screen, "front", 4)))
    assert A.wait_for(["Minecraft"], {2, 4}, 2, 5.0) == (A.FRONT, tool)


def test_a_splash_that_goes_away_does_not_end_the_wait(monkeypatch):
    splash = row(8, "Code.exe", "Visual Studio Code", "Visual Studio Code")
    screen = Screen(monkeypatch, [OPERA, splash], front=8)
    screen.brief.add(8)
    screen.later.append((1.0, lambda: screen.rows.remove(splash)))
    screen.later.append((3.0, lambda: screen.rows.append(CODE)))
    assert A.wait_for(["VS Code"], {2}, 2, 8.0)[1] == CODE


def test_another_window_of_the_same_browser_keeps_the_focus(monkeypatch):
    other = row(6, "opera.exe", "Mail - Opera", "Opera GX Internet Browser", pid=20)
    screen = Screen(monkeypatch, [OPERA, other, CODE], front=6)
    assert A.wait_for(["VS Code"], {2, 6}, 2, 1.0) == (A.BEHIND, CODE) and screen.raised == []


def test_opening_the_assistant_shows_its_own_window(monkeypatch, opening):
    screen = Screen(monkeypatch, [OPERA], front=2)
    monkeypatch.setattr(A, "in_front", lambda rows=None: "Vortis" if screen.front == 99 else "Opera")
    monkeypatch.setattr("core.instance.signal_running", lambda command: setattr(screen, "front", 99) or True)
    answer = O.open_app({"app_name": "Vortis"})
    assert "status=done" in answer and "in_front=true" in answer.lower() and "already_running=true" in answer.lower()


def test_without_a_session_the_late_result_is_spoken_locally(opening):
    class Player:
        heard = []

        def write_log(self, text):
            pass

        def say_offline(self, text):
            self.heard.append(text)
            return True

    report = O._Report()
    report.wait(0.01)
    O._finish(Player(), report, "VS Code", "status=done action=open_app in_front=true")
    assert Player.heard == ["Otvoreno je: VS Code, u prvom planu, ser."] and opening == []


@pytest.mark.skipif(sys.platform != "win32", reason="Windows window manager")
def test_the_real_desktop_can_be_read():
    assert isinstance(A.windows(), list) and isinstance(A.in_front(), str)

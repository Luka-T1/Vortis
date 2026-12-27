"""The opening brief and the briefing built-in on the desktop host (main.py).

- Behind the face lock the opening brief used to return and never come back.
  It now opens when the lock lets go.
- A briefing coroutine that failed was recorded as "ran" with no trace. Its
  failure is now logged and shown in the activity log.
"""
import asyncio
import threading
import time

import pytest

main = pytest.importorskip("main")


class UI:
    def __init__(self):
        self.shown, self.log = [], []

    def show_content(self, title, text):
        self.shown.append((title, text))

    def write_log(self, text):
        self.log.append(text)


def bare(monkeypatch):
    app = main.JarvisLive.__new__(main.JarvisLive)
    app.ui = UI()
    app._routines = None
    app.said = []
    app.plugin_say = app.said.append
    return app


def test_opening_brief_waits_for_the_face_lock(tmp_path, monkeypatch):
    from core import inputlock
    from plugins import morning_brief

    monkeypatch.setattr(morning_brief, "BRIEFS", tmp_path)
    morning_brief.today_path().write_text("Good morning.\n---\n# Schedule\n- nothing", encoding="utf-8")
    timers = []

    class Timer:
        def __init__(self, delay, fn):
            timers.append(fn)

        def start(self):
            pass

    monkeypatch.setattr(main.threading, "Timer", Timer)
    locked = {"on": True}
    monkeypatch.setattr(inputlock, "held", lambda: locked["on"])
    app = bare(monkeypatch)

    app._open_with_brief()
    assert app.ui.shown == [] and app.said == []

    locked["on"] = False
    app._on_input_lock(False)
    assert len(timers) == 1
    timers.pop()()
    assert app.ui.shown and app.ui.shown[0][0] == "Morning brief"
    assert "Good morning." in app.ui.shown[0][1]
    assert app.said and "Good morning." not in app.said[0]
    app._on_input_lock(False)
    assert timers == []                          # only once


def test_failed_briefing_coroutine_is_reported(monkeypatch):
    loop = asyncio.new_event_loop()
    t = threading.Thread(target=loop.run_forever, daemon=True)
    t.start()
    try:
        app = bare(monkeypatch)
        app._loop, app.session = loop, object()

        async def broken(options=None):
            raise RuntimeError("no news today")

        app._send_startup_briefing = broken
        app._routine_builtin("briefing", {})
        for _ in range(100):
            if app.ui.log:
                break
            time.sleep(0.02)
        assert app.ui.log and "no news today" in app.ui.log[0]
    finally:
        loop.call_soon_threadsafe(loop.stop)
        t.join(2)

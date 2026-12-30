"""The unlock PIN, the lock screen and the plugin that locks."""
from __future__ import annotations

import pytest

from core import face_lock, inputlock
from memory import config_manager as cm


@pytest.fixture(autouse=True)
def store(monkeypatch):
    data = {}
    monkeypatch.setattr(cm, "load_api_keys", lambda: data)
    monkeypatch.setattr(cm, "_save_flag", lambda k, v: data.__setitem__(k, v))
    monkeypatch.setattr(inputlock, "_ROUNDS", 10)
    monkeypatch.setattr(inputlock, "_listeners", [])
    monkeypatch.setattr(inputlock, "_pin_opened", [0.0])
    inputlock.release_all()
    inputlock._tries.update(wrong=0, until=0.0)
    yield data
    inputlock.release_all()
    inputlock._tries.update(wrong=0, until=0.0)


def test_only_a_hash_is_kept(store):
    assert inputlock.set_pin("4821") == "" and inputlock.has_pin()
    assert "4821" not in str(store)


def test_weak_pins_are_refused():
    assert inputlock.set_pin("12") and inputlock.set_pin("1111")
    assert not inputlock.has_pin()


def test_change_needs_the_current_pin():
    inputlock.set_pin("4821")
    assert "current" in inputlock.set_pin("9999a", "0000")
    assert inputlock.set_pin("9999a", "4821") == ""


def test_lock_without_a_pin_is_refused():
    assert not inputlock.lock_now() and not inputlock.held()


def test_lock_survives_a_restart_and_the_pin_ends_it(store):
    inputlock.set_pin("4821")
    assert inputlock.lock_now() and store["lock_on"] is True
    inputlock.release_all()                       # the program closed
    assert inputlock.restore() and inputlock.held()
    assert not inputlock.unlock("1234") and inputlock.held()
    assert inputlock.unlock(" 4821 ") and not inputlock.held()
    assert store["lock_on"] is False and not inputlock.restore()


def test_guessing_is_slowed_down():
    inputlock.set_pin("4821")
    inputlock.hold("x")
    for _ in range(5):
        inputlock.unlock("0000")
    assert inputlock.wait_seconds() > 0
    assert not inputlock.unlock("4821") and inputlock.held()      # even the right one waits
    inputlock._tries["until"] = 0.0
    assert inputlock.unlock("4821")


def _loop(monkeypatch, looks, before=lambda i: None):
    lock = face_lock.FaceLock(log=lambda m: None)
    seen = iter(enumerate(looks))

    def look():
        i, v = next(seen)
        before(i)
        return v

    class Stop:
        n = len(looks)

        def wait(self, _t):
            self.n -= 1
            return self.n < 0

    monkeypatch.setattr(lock, "look", look)
    lock._stop = Stop()
    lock._watch_loop(face_lock.Decider(away=0, hits=2))


def test_pin_keeps_a_face_that_is_not_recognised_in(monkeypatch):
    inputlock.set_pin("4821")
    monkeypatch.setattr(face_lock, "_windows_when_away", lambda: False)
    monkeypatch.setattr(face_lock, "lock_screen", lambda: pytest.fail("Windows locked"))
    _loop(monkeypatch, ["none", "stranger", "stranger", "none"],
          lambda i: inputlock.unlock("4821") if i == 1 else None)
    assert not inputlock.held()


def test_plugin(monkeypatch):
    from plugins import lock_vortis

    opened = []

    class Player:
        def show_pin_setup(self):
            opened.append(1)

    assert "PIN window" in lock_vortis.run({"action": "lock"}, Player()) and opened
    inputlock.set_pin("4821")
    assert lock_vortis.run({"action": "lock"}).startswith("Locked") and inputlock.held()


def test_hud_actions_are_ignored_while_locked(monkeypatch):
    web_hud = pytest.importorskip("gui.web_hud")
    calls = []
    monkeypatch.setattr(web_hud, "camera_backdrop", calls.append)
    inputlock.set_pin("4821")
    inputlock.lock_now()
    web_hud.on_action(None, {"type": "camera", "on": True})
    assert not calls
    inputlock.unlock("4821")
    web_hud.on_action(None, {"type": "camera", "on": True})
    assert calls == [True]


def test_lock_screen_covers_and_gives_back():
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6.QtWidgets import QApplication, QPushButton, QWidget

    from gui.lock_screen import LockScreen, PinDialog

    app = QApplication.instance() or QApplication([])
    root = QWidget()
    root.resize(800, 500)
    live, off = QPushButton("a", root), QPushButton("b", root)
    off.setEnabled(False)
    screen = LockScreen(root)
    root.show()
    inputlock.hold("face lock", "the owner is away")
    app.processEvents()
    assert not screen.isVisible() and live.isEnabled()            # no PIN: nothing is covered
    inputlock.release_all()

    d = PinDialog()
    d.new.setText("4821")
    d.again.setText("4822")
    d.save()
    assert not inputlock.has_pin()
    d.again.setText("4821")
    d.save()
    assert inputlock.has_pin()

    inputlock.hold("face lock", "the owner is away")
    app.processEvents()
    assert screen.isVisible() and screen.size() == root.size()
    assert not live.isEnabled()
    screen._pin.setText("0000")
    screen._try()
    assert screen.isVisible() and "not the PIN" in screen._msg.text()
    screen._pin.setText("4821")
    screen._try()
    app.processEvents()
    assert not screen.isVisible() and live.isEnabled() and not off.isEnabled()
    root.close()

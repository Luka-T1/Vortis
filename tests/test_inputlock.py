"""The input lock and Face Lock holding it while the owner is away."""
from __future__ import annotations

import threading

import pytest

from core import face_lock, inputlock


@pytest.fixture(autouse=True)
def clean():
    inputlock.release_all()
    inputlock._listeners.clear()
    yield
    inputlock.release_all()
    inputlock._listeners.clear()


def test_hold_release_and_listeners():
    seen = []
    inputlock.on_change(seen.append)
    assert not inputlock.held()
    inputlock.hold("a", "why")
    inputlock.hold("b")
    assert inputlock.held() and inputlock.holder() == ("a", "why")
    inputlock.release("a")
    assert inputlock.held()
    inputlock.release("b")
    inputlock.release("b")
    assert not inputlock.held() and seen == [True, False]
    with pytest.raises(ValueError):
        inputlock.hold("")


class FakeStop:
    """_stop.wait() that ends the loop after a script of looks."""

    def __init__(self, n):
        self.n = n

    def wait(self, _t):
        self.n -= 1
        return self.n < 0

    def set(self):
        self.n = -1

    def clear(self):
        pass


def run_loop(monkeypatch, looks, windows_when_away=False):
    lock = face_lock.FaceLock(log=lambda m: None)
    it = iter(looks)

    def look():
        v = next(it)
        if isinstance(v, Exception):
            raise v
        return v
    monkeypatch.setattr(lock, "look", look)
    monkeypatch.setattr(face_lock, "lock_screen", lambda: locked.append(1) or True)
    monkeypatch.setattr(face_lock, "_windows_when_away", lambda: windows_when_away)
    locked: list = []
    states: list = []
    inputlock.on_change(states.append)
    lock._stop = FakeStop(len(looks))
    lock._watch_loop(face_lock.Decider(away=0, hits=2))
    return locked, states


def test_owner_away_holds_input_and_return_releases(monkeypatch):
    locked, states = run_loop(monkeypatch, ["none", "none", "owner"])
    assert states == [True, False] and locked == []


def test_stranger_also_locks_windows(monkeypatch):
    locked, states = run_loop(monkeypatch, ["stranger", "stranger"])
    assert inputlock.held() and locked == [1]


def test_a_broken_camera_never_locks_the_owner_out(monkeypatch):
    err = RuntimeError("no picture")
    locked, states = run_loop(monkeypatch, ["none", err, err, err])
    assert states == [True, False] and not inputlock.held()


def test_turning_face_lock_off_releases_input():
    inputlock.hold(face_lock.HOLD, "away")
    face_lock.FaceLock(log=lambda m: None).disarm()
    assert not inputlock.held()

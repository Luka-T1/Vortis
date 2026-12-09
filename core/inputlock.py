"""
core/inputlock.py - hold this computer's own input until a holder lets go.

One shared capability: while something HOLDS the lock, the assistant does not
take input from this computer. The holder here is Face Lock (core/face_lock),
which holds it while the owner is away and lets go when it sees them again.

    hold(owner, reason)   take the lock (one per owner; any held = locked)
    release(owner)        let go of it
    release_all()         let go of every hold (Stop all, shutdown)
    held() / holder()     is anything holding it, and who / why
    on_change(fn)         fn(held: bool) after the lock is taken or let go

WHAT IS HELD
    This computer's microphone (main.py drops its audio before anything, the
    wake word included), text typed into the HUD, commands from the web
    dashboard, and what the assistant would say to the room by itself
    (routines wait: an opening briefing is not for whoever happens to sit
    down).

THE WAY BACK IN
    There is no lock screen and no licence key. The owner is let back in by
    Face Lock seeing their face; and Face Lock lets go by itself when it is
    turned off, when Stop all is used, or when the camera stops giving
    pictures - so a broken camera never locks the owner out of their own
    assistant. Someone else at the keyboard is answered by Face Lock locking
    the Windows session, as before.

It is a lock against people at the keyboard, not against a program running
as this user, which can do anything this one can.

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0 (without its
lock screen and licence-key unlock).
"""
from __future__ import annotations

import threading
from typing import Callable

_lock = threading.RLock()
_holds: dict[str, str] = {}            # owner -> reason
_listeners: list[Callable[[bool], None]] = []


def _notify(now_held: bool) -> None:
    for fn in list(_listeners):
        try:
            fn(now_held)
        except Exception as e:
            print(f"[inputlock] listener failed: {type(e).__name__}: {e}")


def hold(owner: str, reason: str = "") -> None:
    """Take the lock for `owner` (again: only updates the reason)."""
    owner = str(owner or "").strip()
    if not owner:
        raise ValueError("a hold needs an owner")
    with _lock:
        was = bool(_holds)
        _holds[owner] = str(reason or "")
    if not was:
        _notify(True)


def release(owner: str) -> None:
    with _lock:
        if _holds.pop(str(owner or "").strip(), None) is None:
            return
        now = bool(_holds)
    if not now:
        _notify(False)


def release_all() -> None:
    with _lock:
        if not _holds:
            return
        _holds.clear()
    _notify(False)


def held() -> bool:
    with _lock:
        return bool(_holds)


def holder() -> tuple[str, str]:
    """(owner, reason) of a hold, ("", "") when nothing holds the lock."""
    with _lock:
        for owner, reason in _holds.items():
            return owner, reason
    return "", ""


def on_change(fn: Callable[[bool], None]) -> None:
    with _lock:
        if fn not in _listeners:
            _listeners.append(fn)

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
    Face Lock lets go when it sees the owner, and by itself when it is turned
    off, when Stop all is used, or when the camera stops giving pictures - so a
    broken camera never locks the owner out of their own assistant. Someone
    else at the keyboard is answered by Face Lock locking the Windows session.

    With a PIN set (SETUP, UNLOCK PIN) the lock screen (gui/lock_screen) covers
    the window while anything holds the lock, and the PIN opens it. Only a
    salted PBKDF2 hash is kept, wrong tries are slowed down, and the current
    PIN is needed to change it. Without a PIN nothing is covered, because there
    would be no sure way back in. lock_now() is the user's own lock; it needs a
    PIN and survives a restart of the program.

It is a lock against people at the keyboard, not against a program running
as this user, which can do anything this one can.

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import threading
import time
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


# ── the PIN ──────────────────────────────────────────────────────────────────

MANUAL = "the user"
_ROUNDS = 200_000
_FREE_TRIES = 5
_PAUSE_FIRST = 30.0
_PAUSE_MOST = 300.0
_tries = {"wrong": 0, "until": 0.0}
_pin_opened = [0.0]


def _saved() -> dict:
    from memory.config_manager import load_api_keys

    v = load_api_keys().get("lock_pin")
    return v if isinstance(v, dict) and v.get("hash") and v.get("salt") else {}


def _save(key: str, value) -> None:
    from memory.config_manager import _save_flag

    _save_flag(key, value)


def _hash(pin: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), salt, _ROUNDS).hex()


def _matches(typed: str, saved: dict) -> bool:
    try:
        got = _hash(str(typed or "").strip(), bytes.fromhex(saved["salt"]))
    except Exception:
        return False
    return hmac.compare_digest(got, str(saved.get("hash") or ""))


def _count_wrong() -> None:
    with _lock:
        _tries["wrong"] += 1
        over = _tries["wrong"] - _FREE_TRIES
        if over >= 0:
            _tries["until"] = time.monotonic() + min(_PAUSE_MOST, _PAUSE_FIRST * 2 ** min(over, 10))


def has_pin() -> bool:
    try:
        return bool(_saved())
    except Exception:
        return False


def pin_problem(pin: str) -> str:
    """"" when `pin` can be used, else why not."""
    pin = str(pin or "").strip()
    if len(pin) < 4:
        return "it needs at least 4 characters"
    if len(set(pin)) == 1:
        return "it is one character repeated"
    return ""


def set_pin(pin: str, current: str = "") -> str:
    """Save a new PIN; "" when saved, else why not. A PIN already set must be given."""
    pin = str(pin or "").strip()
    problem = pin_problem(pin)
    if problem:
        return problem
    saved = _saved()
    if saved:
        if wait_seconds():
            return f"too many wrong tries, wait {wait_seconds()} s"
        if not _matches(current, saved):
            _count_wrong()
            return "the current PIN is not right"
    salt = os.urandom(16)
    _save("lock_pin", {"salt": salt.hex(), "hash": _hash(pin, salt)})
    if not _matches(pin, _saved()):
        return "it could not be saved"
    with _lock:
        _tries.update(wrong=0, until=0.0)
    return ""


def wait_seconds() -> int:
    """How long before another PIN may be tried (0: now)."""
    with _lock:
        return max(0, int(-(-(_tries["until"] - time.monotonic()) // 1)))


def unlock(typed: str) -> bool:
    """The right PIN lets go of every hold."""
    if wait_seconds():
        return False
    saved = _saved()
    if not saved or not _matches(typed, saved):
        _count_wrong()
        return False
    with _lock:
        _tries.update(wrong=0, until=0.0)
        _pin_opened[0] = time.monotonic()
        mine = MANUAL in _holds
    if mine:
        _save("lock_on", False)
    release_all()
    return True


def pin_opened_at() -> float:
    """When the PIN last opened the lock (time.monotonic, 0.0: never)."""
    return _pin_opened[0]


def lock_now() -> bool:
    """The user's own lock; False without a PIN."""
    if not has_pin():
        return False
    _save("lock_on", True)
    hold(MANUAL, "you locked it")
    return True


def restore() -> bool:
    """Lock again at start when the program was closed while locked."""
    from memory.config_manager import load_api_keys

    if load_api_keys().get("lock_on") is True and has_pin():
        hold(MANUAL, "it was locked when it closed")
        return True
    return False

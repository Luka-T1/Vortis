"""Away mode: Windows session lock starts it, unlock ends it with a spoken catch-up. No camera."""
from __future__ import annotations

import sys
import threading
import time
from typing import Callable

from core import hold

REASON = "away"
POLL_SECONDS = 3.0
DELIVER_WAIT = 600.0

_lock = threading.Lock()
_thread: threading.Thread | None = None
_stop = threading.Event()
_ready: Callable[[], bool] = lambda: False
_prompt: Callable[[str], None] = lambda text: None
_log: Callable[[str], None] = print
_manual = False


def is_locked() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        desk = user32.OpenInputDesktop(0, False, 0x0100)
        if not desk:
            return True
        try:
            return not user32.SwitchDesktop(desk)
        finally:
            user32.CloseDesktop(desk)
    except Exception:
        return False


def lock_workstation() -> bool:
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.user32.LockWorkStation())
    except Exception:
        return False


def active() -> bool:
    return hold.since(REASON) is not None


def enter(manual: bool = False) -> None:
    global _manual
    with _lock:
        _manual = _manual or manual
    if not active():
        hold.set_reason(REASON, True)
        _log("SYS: away mode on")


def leave() -> str | None:
    global _manual
    started = hold.since(REASON)
    if started is None:
        return None
    with _lock:
        _manual = False
    hold.set_reason(REASON, False)
    _log("SYS: away mode off")
    minutes = (time.time() - started) / 60
    items = [] if hold.active() else hold.drain()
    return hold.catch_up_prompt(items, minutes, "away")


def status() -> dict:
    started = hold.since(REASON)
    return {"active": started is not None, "manual": _manual,
            "minutes": round((time.time() - started) / 60) if started else 0,
            "held": len(hold.pending())}


def deliver(text: str, wait: float = DELIVER_WAIT) -> None:
    def run() -> None:
        end = time.monotonic() + wait
        while time.monotonic() < end and not _stop.is_set():
            try:
                if _ready():
                    _prompt(text)
                    return
            except Exception as e:
                _log(f"[Away] {e}")
            time.sleep(2)
        _log("[Away] catch-up not delivered, the assistant was not ready")
    threading.Thread(target=run, daemon=True, name="away-catchup").start()


def step(locked: bool, was_locked: bool) -> str | None:
    if locked and not was_locked:
        enter()
    elif was_locked and not locked:
        return leave()
    return None


def _loop() -> None:
    was = is_locked()
    if was:
        enter()
    while not _stop.wait(POLL_SECONDS):
        now = is_locked()
        if now != was:
            text = step(now, was)
            if text:
                deliver(text)
            was = now


def start(ready: Callable[[], bool], prompt: Callable[[str], None],
          log: Callable[[str], None] = print) -> None:
    global _thread, _ready, _prompt, _log
    _ready, _prompt, _log = ready, prompt, log
    if sys.platform != "win32":
        return
    with _lock:
        if _thread is None:
            _stop.clear()
            _thread = threading.Thread(target=_loop, daemon=True, name="away")
            _thread.start()


def stop() -> None:
    global _thread
    _stop.set()
    _thread = None

from __future__ import annotations

import itertools
import threading

WAIT = 120.0
_ids = itertools.count(1)
_lock = threading.Lock()
_pending: dict = {}
_state = {"live": False}


def enable(live: bool = True) -> None:
    _state["live"] = bool(live)


def _show(card) -> None:
    from core.hud_state import STATE

    STATE.update(approval=card)


def ask(title: str, detail: str = "", ok_label: str = "APPROVE", timeout: float = WAIT) -> bool:
    if not _state["live"]:
        return False
    key = str(next(_ids))
    slot = {"event": threading.Event(), "ok": False}
    with _lock:
        _pending[key] = slot
    _show({"id": key, "title": str(title)[:80], "detail": str(detail)[:400], "ok": ok_label[:16]})
    try:
        slot["event"].wait(timeout)
        return bool(slot["ok"])
    finally:
        with _lock:
            _pending.pop(key, None)
            left = next(iter(_pending), None)
        if left is None:
            _show(None)


def answer(key, ok: bool) -> bool:
    with _lock:
        slot = _pending.get(str(key))
    if slot is None:
        return False
    slot["ok"] = bool(ok)
    slot["event"].set()
    return True

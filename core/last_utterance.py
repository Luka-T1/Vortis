from __future__ import annotations

import threading
import time

MAX_AGE = 30.0
MAX_CHARS = 300

_lock = threading.Lock()
_text = ""
_at = 0.0


def record(text: str, now: float | None = None) -> None:
    global _text, _at
    clean = " ".join(str(text or "").split())[-MAX_CHARS:]
    if not clean:
        return
    with _lock:
        _text = clean
        _at = time.monotonic() if now is None else now


def latest(max_age: float = MAX_AGE, now: float | None = None) -> str:
    moment = time.monotonic() if now is None else now
    with _lock:
        if not _text or moment - _at > max_age:
            return ""
        return _text


def at() -> float:
    """When the last words were heard (time.monotonic); 0 when there are none."""
    with _lock:
        return _at


def consume(max_age: float = MAX_AGE, now: float | None = None) -> str:
    global _text, _at
    moment = time.monotonic() if now is None else now
    with _lock:
        text, at = _text, _at
        _text, _at = "", 0.0
    if not text or moment - at > max_age:
        return ""
    return text


def clear() -> None:
    global _text, _at
    with _lock:
        _text, _at = "", 0.0

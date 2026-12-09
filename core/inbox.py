"""What arrived while the user looked elsewhere: finished results, new finds, messages."""
from __future__ import annotations

import threading
import time
from collections import deque


def ago(seconds: float) -> str:
    s = max(0, int(seconds))
    if s < 60:
        return "NOW"
    if s < 3600:
        return f"{s // 60} MIN"
    if s < 86400:
        return f"{s // 3600} H"
    return f"{s // 86400} D"


class Inbox:
    def __init__(self, size: int = 24):
        self._rows: deque = deque(maxlen=size)
        self._lock = threading.Lock()
        self.version = 0

    def add(self, kind: str, text: str, key: str = "") -> None:
        text = " ".join(str(text or "").split())
        if not text:
            return
        row = {"kind": str(kind or "NOTE").upper()[:12], "text": text, "t": time.time(), "key": key}
        with self._lock:
            if key:
                kept = [r for r in self._rows if r["key"] != key]
                self._rows.clear()
                self._rows.extend(kept)
            self._rows.append(row)
            self.version += 1

    def rows(self, n: int = 6, now: float | None = None) -> list:
        now = time.time() if now is None else now
        with self._lock:
            items = list(self._rows)[-n:]
        return [[r["kind"], r["text"], ago(now - r["t"])] for r in reversed(items)]

    def clear(self) -> None:
        with self._lock:
            self._rows.clear()
            self.version += 1


INBOX = Inbox()

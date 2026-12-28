"""What the reactor HUD shows, shared by the window, the TV and the phone.

Any thread may write; readers take a JSON snapshot together with a version
number so they only redraw when something changed.
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from typing import Any, Callable, Optional

_PREFIX_DROP = ("DBG:",)
_PREFIX_SYS = ("SYS:", "ERR:")


# Everything on the page that voice can close.
SURFACES = ("doc", "card", "holo", "clay", "views")


def _is_up(key: str, value) -> bool:
    return bool((value or {}).get("open")) if key in ("holo", "clay") else bool(value)


def _came_up(key: str, old, new) -> bool:
    if key == "views":
        return bool(set(new or []) - set(old or []))
    if key == "doc" and old and new and new.get("keep"):
        return False                          # the same document, redrawn
    return _is_up(key, new) and (key == "doc" or not _is_up(key, old))


class HudState:
    def __init__(self):
        self._lock = threading.Lock()
        self._data: dict[str, Any] = {"status": "CONNECTING", "level": 0.0, "camera_backdrop": False}
        self._log: deque = deque(maxlen=12)
        self._version = 0
        self._changed = threading.Condition(self._lock)
        self._toast_n = 0
        self._shown: dict[str, int] = {}     # what is on screen -> when it came up (a counter)
        self._shown_n = 0
        self.on_action: Optional[Callable[[dict], None]] = None

    def update(self, **fields) -> None:
        with self._lock:
            for k, v in fields.items():
                if self._data.get(k) != v:
                    if k in SURFACES and _came_up(k, self._data.get(k), v):
                        self._shown_n += 1
                        self._shown[k] = self._shown_n
                    self._data[k] = v
                    self._version += 1
            self._changed.notify_all()

    def newest_first(self) -> list:
        """The surfaces on screen now, the one that came up last first."""
        with self._lock:
            up = [k for k in SURFACES if _is_up(k, self._data.get(k))]
            return sorted(up, key=lambda k: -self._shown.get(k, 0))

    def merge(self, key: str, **fields) -> None:
        with self._lock:
            cur = dict(self._data.get(key) or {})
            cur.update(fields)
            if cur != self._data.get(key):
                self._data[key] = cur
                self._version += 1
                self._changed.notify_all()

    def level(self, value: float) -> None:
        with self._lock:
            v = max(0.0, min(1.0, float(value)))
            if v < 0.02:
                v = 0.0
            cur = self._data.get("level", 0.0)
            if (v > cur or v < 0.02) and round(v, 3) != cur:
                self._data["level"] = round(v, 3)
                self._version += 1

    def log(self, text: str) -> None:
        text = " ".join(str(text or "").split())
        if not text or text.upper().startswith(_PREFIX_DROP):
            return
        head = text[:4].upper()
        caption = not head.startswith(_PREFIX_SYS)
        if not caption:
            text = text[4:].strip()
        if head == "ERR:":
            from core.errlog import ERRORS

            ERRORS.add(text)
        with self._lock:
            self._log.append([time.strftime("%H:%M:%S"), text])
            self._data["log"] = list(self._log)
            if caption:
                self._data["caption"] = text
            self._version += 1
            self._changed.notify_all()

    def toast(self, text: str) -> None:
        with self._lock:
            self._toast_n += 1
            self._data["toast"] = {"id": f"{time.time():.3f}-{self._toast_n}", "text": str(text)}
            self._version += 1
            self._changed.notify_all()

    def get(self, key: str, default=None):
        with self._lock:
            return self._data.get(key, default)

    def version(self) -> int:
        with self._lock:
            return self._version

    def snapshot(self) -> tuple[int, str]:
        with self._lock:
            data = dict(self._data)
            version = self._version
            self._data["level"] = round(self._data.get("level", 0.0) * 0.6, 3)
        return version, json.dumps(data, ensure_ascii=False, separators=(",", ":"))

    def wait(self, version: int, timeout: float) -> int:
        with self._lock:
            if self._version == version:
                self._changed.wait(timeout)
            return self._version

    def action(self, payload) -> None:
        if isinstance(payload, str):
            try:
                payload = json.loads(payload)
            except ValueError:
                return
        if not isinstance(payload, dict) or not self.on_action:
            return
        try:
            self.on_action(payload)
        except Exception as e:
            print(f"[HUD] action {payload}: {e}")


STATE = HudState()

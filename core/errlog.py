"""Errors and warnings from every part of the app, kept for the HUD events panel."""
from __future__ import annotations

import logging
import re
import sys
import threading
import time
from collections import deque

_WORDS = re.compile(r"(\w(Error|Exception|Warning):|\b(error|errors|exception|traceback|failed|failure|crash(ed)?|refused|timed out|timeout|unavailable)\b)", re.I)
_SKIP = re.compile(r"^(traceback \(most recent call last\)|during handling of|the above exception)", re.I)
_TAG = re.compile(r"^\[([^\]]{1,24})\]\s*")


class ErrorLog:
    def __init__(self, size: int = 40):
        self._lock = threading.Lock()
        self._rows: deque = deque(maxlen=size)
        self.version = 0

    def add(self, text: str, source: str = "") -> None:
        text = " ".join(str(text or "").split())
        if not text:
            return
        if not source:
            m = _TAG.match(text)
            if m:
                source, text = m.group(1), text[m.end():]
        source = (source or "APP").upper()[:14]
        with self._lock:
            last = self._rows[-1] if self._rows else None
            if last and last[1] == source and last[2] == text:
                last[0] = time.strftime("%H:%M:%S")
                last[3] += 1
            else:
                self._rows.append([time.strftime("%H:%M:%S"), source, text[:300], 1])
            self.version += 1

    def rows(self, n: int = 40) -> list:
        with self._lock:
            return [list(r) for r in list(self._rows)[-n:]]

    def clear(self) -> None:
        with self._lock:
            self._rows.clear()
            self.version += 1


ERRORS = ErrorLog()


def looks_like_error(line: str) -> bool:
    s = line.strip()
    if not s or line[:1].isspace() or _SKIP.match(s):
        return False
    return bool(_WORDS.search(s))


class _Tee:
    def __init__(self, stream, log: ErrorLog):
        self._stream = stream
        self._log = log
        self._buf = ""

    def write(self, data):
        n = self._stream.write(data) if self._stream else len(data)
        try:
            self._buf += data
            while "\n" in self._buf:
                line, self._buf = self._buf.split("\n", 1)
                if looks_like_error(line):
                    self._log.add(line)
            if len(self._buf) > 4000:
                self._buf = ""
        except Exception:
            self._buf = ""
        return n

    def flush(self):
        if self._stream:
            self._stream.flush()

    def __getattr__(self, name):
        return getattr(self._stream, name)


class _Handler(logging.Handler):
    def __init__(self, log: ErrorLog):
        super().__init__(logging.WARNING)
        self._log = log

    def emit(self, record):
        try:
            self._log.add(record.getMessage(), record.name.split(".")[-1])
        except Exception:
            pass


_installed = [False]


def install(log: ErrorLog = ERRORS) -> None:
    if _installed[0]:
        return
    _installed[0] = True
    logging.getLogger().addHandler(_Handler(log))
    out, err = sys.stdout, sys.stderr
    if out is not None:
        sys.stdout = _Tee(out, log)
    if err is out:
        sys.stderr = sys.stdout
    elif err is not None:
        sys.stderr = _Tee(err, log)
    prev_sys, prev_thread = sys.excepthook, threading.excepthook

    def on_error(kind, value, tb):
        log.add(f"{kind.__name__}: {value}", "CRASH")
        prev_sys(kind, value, tb)

    def on_thread(args):
        name = args.thread.name if args.thread else "thread"
        log.add(f"{args.exc_type.__name__}: {args.exc_value}", name)
        prev_thread(args)

    sys.excepthook = on_error
    threading.excepthook = on_thread

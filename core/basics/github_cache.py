from __future__ import annotations

import json
import os
import threading
import time
from datetime import datetime
from pathlib import Path

from core import github_inbox

PATH = Path.home() / ".vortis" / "github_cache.json"
FRESH_S = 120.0
WAIT_S = 2.5

_lock = threading.Lock()
_busy: list[threading.Event] = []


def read() -> tuple[list[dict] | None, datetime | None]:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        rows = [dict(r, when=datetime.fromisoformat(r["when"])) for r in data["items"] if not github_inbox.blocked(*map(str, r.values()))]
        return rows, datetime.fromisoformat(data["at"])
    except (OSError, ValueError, KeyError, TypeError):
        return None, None


def _store(rows: list[dict]) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    body = {"at": datetime.now().astimezone().isoformat(), "items": [dict(r, when=r["when"].isoformat()) for r in rows]}
    part = PATH.with_suffix(".part")
    part.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    os.replace(part, PATH)


def refresh() -> threading.Event:
    with _lock:
        if _busy:
            return _busy[0]
        done = threading.Event()
        _busy.append(done)

    def work():
        try:
            _store(github_inbox.collect())
        except Exception as e:
            print(f"[Basics] github refresh: {type(e).__name__}: {str(e)[:120]}")
        finally:
            with _lock:
                _busy.clear()
            done.set()

    threading.Thread(target=work, name="github-cache", daemon=True).start()
    return done


def items(wait: float = WAIT_S) -> tuple[list[dict] | None, datetime | None]:
    rows, when = read()
    if when is not None and (datetime.now().astimezone() - when).total_seconds() < FRESH_S:
        return rows, when
    refresh().wait(wait)
    return read()


def keep_warm(every: float = 600.0, stop: threading.Event | None = None) -> threading.Event:
    stop = stop or threading.Event()

    def loop():
        while not stop.is_set():
            refresh()
            stop.wait(every)

    threading.Thread(target=loop, name="github-cache-warm", daemon=True).start()
    return stop

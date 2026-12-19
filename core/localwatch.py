from __future__ import annotations

import logging
import threading

from core import agenda, notify_cache

log = logging.getLogger("vortis.localwatch")

INTERVAL = 30.0

_thread: threading.Thread | None = None
_stop = threading.Event()
_denied_told = False


def _tick(alert) -> None:
    global _denied_told
    try:
        result = notify_cache.poll()
    except Exception as exc:
        log.error("notification poll failed: %r", exc)
        result = ""
    if result == notify_cache.DENIED and not _denied_told:
        _denied_told = True
        try:
            alert(result, True)
        except Exception:
            pass
    try:
        agenda.tick()
    except Exception as exc:
        log.error("agenda tick failed: %r", exc)
    try:
        from core import social_queue

        social_queue.tick()
    except Exception as exc:
        log.error("social queue tick failed: %r", exc)
    try:
        from core import social_pack

        social_pack.tick()
    except Exception as exc:
        log.error("social pack tick failed: %r", exc)


def _run(alert) -> None:
    while not _stop.is_set():
        _tick(alert)
        _stop.wait(INTERVAL)


def start(alert) -> threading.Thread:
    global _thread
    if _thread and _thread.is_alive():
        return _thread
    _stop.clear()
    _thread = threading.Thread(target=_run, args=(alert,), name="local-watch", daemon=True)
    _thread.start()
    return _thread


def stop() -> None:
    _stop.set()

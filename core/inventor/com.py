"""Autodesk Inventor over COM, from one dedicated thread.

COM objects belong to the thread that created them, so every call to
Inventor goes through this worker's queue.
"""
from __future__ import annotations

import queue
import threading
import time
from concurrent.futures import Future
from typing import Any, Callable, Optional

PROG_ID = "Inventor.Application"


class InventorUnavailable(RuntimeError):
    pass


def _connect(launch: bool):
    try:
        import pythoncom  # noqa: F401
        import win32com.client
    except ImportError as e:
        raise InventorUnavailable("pywin32 is not installed (pip install pywin32)") from e
    try:
        return win32com.client.GetActiveObject(PROG_ID)
    except Exception:
        if not launch:
            raise InventorUnavailable("Inventor is not running")
    try:
        app = win32com.client.Dispatch(PROG_ID)
        app.Visible = True
        return app
    except Exception as e:
        raise InventorUnavailable(f"Inventor cannot start: {e}") from e


class ComWorker:
    def __init__(self, connect: Callable[[bool], Any] = _connect):
        self._connect = connect
        self._q: "queue.Queue[tuple[Callable, Future, bool]]" = queue.Queue()
        self._app = None
        self._idle: list[Callable[[Any], None]] = []
        self._thread: Optional[threading.Thread] = None
        self._lock = threading.Lock()
        self._idle_err_t = -1e9

    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._loop, daemon=True, name="inventor-com")
            self._thread.start()

    def on_idle(self, fn: Callable[[Any], None]) -> None:
        self._idle.append(fn)

    def submit(self, fn: Callable[[Any], Any], launch: bool = False) -> Future:
        self.start()
        fut: Future = Future()
        self._q.put((fn, fut, launch))
        return fut

    def call(self, fn: Callable[[Any], Any], launch: bool = False, timeout: float = 60.0):
        return self.submit(fn, launch).result(timeout)

    def _app_for(self, launch: bool):
        if self._app is not None:
            try:
                _ = self._app.Caption
                return self._app
            except Exception:
                self._app = None
        self._app = self._connect(launch)
        return self._app

    def _idle_failed(self, err: Exception) -> None:
        now = time.monotonic()
        if now - self._idle_err_t >= 10.0:
            self._idle_err_t = now
            print(f"SYS: Inventor idle step failed: {err}")

    def _loop(self) -> None:
        try:
            import pythoncom

            pythoncom.CoInitialize()
        except ImportError:
            pass
        while True:
            try:
                fn, fut, launch = self._q.get(timeout=1 / 30)
            except queue.Empty:
                if self._app is not None:
                    for idle in self._idle:
                        try:
                            idle(self._app)
                        except Exception as e:
                            self._app = None
                            self._idle_failed(e)
                            break
                continue
            if not fut.set_running_or_notify_cancel():
                continue
            try:
                fut.set_result(fn(self._app_for(launch)))
            except BaseException as e:
                fut.set_exception(e)

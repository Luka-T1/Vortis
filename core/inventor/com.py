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


READY_TIMEOUT = 180.0
IMAGE = "Inventor.exe"


def inventor_pids() -> list[int]:
    """Process ids of every running Inventor.exe, empty when none or unknown."""
    try:
        import subprocess

        out = subprocess.run(["tasklist", "/fi", f"imagename eq {IMAGE}", "/fo", "csv", "/nh"],
                             capture_output=True, text=True, timeout=15).stdout
    except Exception:
        return []
    pids = []
    for line in out.splitlines():
        cells = [c.strip('"') for c in line.split('","')]
        if len(cells) > 1 and cells[0].strip('"').lower() == IMAGE.lower() and cells[1].strip('"').isdigit():
            pids.append(int(cells[1].strip('"')))
    return pids


class Connector:
    """Attach to a running Inventor or start one and wait until it is Ready.

    An instance started with -Embedding that is not in the running object
    table cannot be attached to; such an instance is left alone and a private
    one is started instead. Every instance this connector started is
    remembered so it can be closed again with quit_launched().
    """

    def __init__(self, client=None, pids: Callable[[], list] = inventor_pids,
                 sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic, timeout: float = READY_TIMEOUT):
        self._client = client
        self._pids = pids
        self._sleep = sleep
        self._clock = clock
        self.timeout = timeout
        self.launched: list = []
        self.launched_pids: list[int] = []

    def client(self):
        if self._client is None:
            try:
                import pythoncom  # noqa: F401
                import win32com.client
            except ImportError as e:
                raise InventorUnavailable("pywin32 nije instaliran (pip install pywin32), pa ne mogu da dosegnem Inventor") from e
            self._client = win32com.client
        return self._client

    def _wrap(self, app):
        """Late-bound wrapper: a generated type cache would otherwise hide members of derived types."""
        if getattr(self._client, "dynamic", None) is None:
            return app
        try:
            from core.inventor import dispatch

            return dispatch.wrap(app)
        except Exception:
            return app

    def _ready(self, app) -> bool:
        try:
            return bool(app.Ready)
        except Exception:
            return False

    def wait_ready(self, app, what: str):
        deadline = self._clock() + self.timeout
        while not self._ready(app):
            if self._clock() >= deadline:
                raise InventorUnavailable(
                    f"Inventor se pokrenuo ali nije postao spreman za {int(self.timeout)} sekundi ({what}); "
                    "proveri da li čeka na dijalog ili licencu")
            self._sleep(1.0)
        return app

    def attach(self):
        try:
            return self._wrap(self.client().GetActiveObject(PROG_ID))
        except InventorUnavailable:
            raise
        except Exception:
            return None

    def connect(self, launch: bool, visible: bool = True):
        client = self.client()
        app = self.attach()
        if app is not None:
            return self.wait_ready(app, "pokrenut ranije")
        for mine in list(self.launched):
            try:
                _ = mine.Caption
                return self.wait_ready(mine, "već pokrenut")
            except InventorUnavailable:
                raise
            except Exception:
                self.launched.remove(mine)
        running = self._pids()
        if not launch:
            if running:
                raise InventorUnavailable(
                    "Inventor radi, ali se ne može povezati (nije u tabeli aktivnih objekata); "
                    "pokreni ga normalno ili reci 'novi deo' da pokrenem svoj")
            raise InventorUnavailable("Inventor nije pokrenut")
        before = set(running)
        try:
            app = self._wrap(client.Dispatch(PROG_ID))
        except Exception as e:
            raise InventorUnavailable(f"Inventor ne može da se pokrene: {e}") from e
        self.launched.append(app)
        self.launched_pids.extend(sorted(set(self._pids()) - before))
        self.wait_ready(app, "novi proces")
        if visible:
            try:
                app.Visible = True
            except Exception:
                pass
        return app

    def quit_launched(self) -> list[int]:
        """Quit only the instances this connector started; returns their pids."""
        done = list(self.launched_pids)
        for app in self.launched:
            try:
                app.Quit()
            except Exception:
                pass
        self.launched.clear()
        self.launched_pids.clear()
        return done


CONNECTOR = Connector()


def _connect(launch: bool):
    return CONNECTOR.connect(launch)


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

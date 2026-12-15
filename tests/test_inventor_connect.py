import sys
import time
from concurrent.futures import Future
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.inventor import com
from core.inventor.service import InventorService


class FakeWorker:
    def __init__(self, fail=False):
        self.calls = []
        self.fail = fail

    def on_idle(self, fn):
        pass

    def submit(self, fn, launch=False):
        self.calls.append(launch)
        fut = Future()
        if self.fail:
            fut.set_exception(RuntimeError("down"))
        else:
            fut.set_result("Inventor")
        return fut


def test_camera_connects_to_running_inventor_and_throttles(monkeypatch):
    w = FakeWorker(fail=True)
    s = InventorService(w)
    clock = [1.0]
    monkeypatch.setattr(time, "monotonic", lambda: clock[0])
    s.camera("orbit", 0.1, 0.0)
    s.camera("orbit", 0.1, 0.0)
    assert w.calls == [False] and not s.connected
    clock[0] = 7.0
    w.fail = False
    s.camera("orbit", 0.1, 0.0)
    assert len(w.calls) == 2 and s.connected
    s.camera("orbit", 0.1, 0.0)
    assert s._orbit[0] > 0


def test_idle_error_drops_stale_app_and_logs_rarely(monkeypatch, capsys):
    class App:
        Caption = "x"

    w = com.ComWorker(connect=lambda launch: App())
    clock = [100.0]
    monkeypatch.setattr(com.time, "monotonic", lambda: clock[0])
    w._app = App()
    for _ in range(3):
        w._app = App()
        try:
            raise RuntimeError("camera gone")
        except RuntimeError as e:
            w._app = None
            w._idle_failed(e)
    assert w._app is None
    assert capsys.readouterr().out.count("idle step failed") == 1
    clock[0] = 111.0
    w._idle_failed(RuntimeError("again"))
    assert capsys.readouterr().out.count("idle step failed") == 1


def test_loop_clears_app_when_idle_camera_raises():
    class App:
        Caption = "x"

    def boom(app):
        raise RuntimeError("camera")

    w = com.ComWorker(connect=lambda launch: App())
    w.on_idle(boom)
    w.call(lambda app: app.Caption)
    deadline = time.time() + 2
    while w._app is not None and time.time() < deadline:
        time.sleep(0.02)
    assert w._app is None

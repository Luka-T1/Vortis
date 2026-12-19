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


class FakeApp:
    def __init__(self, ready_after=0):
        self.polls = 0
        self.ready_after = ready_after
        self.Caption = "Inventor"
        self.Visible = False
        self.quit = False

    @property
    def Ready(self):
        self.polls += 1
        return self.polls > self.ready_after

    def Quit(self):
        self.quit = True


class FakeClient:
    def __init__(self, active=None, dispatched=None):
        self.active = active
        self.dispatched = dispatched
        self.dispatch_calls = 0

    def GetActiveObject(self, prog):
        if self.active is None:
            raise RuntimeError("Operation unavailable")
        return self.active

    def Dispatch(self, prog):
        self.dispatch_calls += 1
        if self.dispatched is None:
            raise RuntimeError("class not registered")
        return self.dispatched


def _connector(client, pids=lambda: [], timeout=5.0):
    clock = [0.0]

    def sleep(s):
        clock[0] += s

    return com.Connector(client=client, pids=pids, sleep=sleep, clock=lambda: clock[0], timeout=timeout)


def test_attaches_to_running_instance_and_waits_until_ready():
    app = FakeApp(ready_after=2)
    c = _connector(FakeClient(active=app))
    assert c.connect(False) is app and c.launched == []


def test_not_running_without_launch_gives_clear_reason():
    c = _connector(FakeClient())
    try:
        c.connect(False)
    except com.InventorUnavailable as e:
        assert "nije pokrenut" in str(e)
    else:
        raise AssertionError("expected failure")


def test_instance_outside_rot_is_reported_not_attached():
    c = _connector(FakeClient(), pids=lambda: [25912])
    try:
        c.connect(False)
    except com.InventorUnavailable as e:
        assert "ne može povezati" in str(e)
    else:
        raise AssertionError("expected failure")


def test_launch_starts_private_instance_waits_ready_and_remembers_pid():
    app = FakeApp(ready_after=3)
    seen = [[25912], [25912, 777]]
    c = _connector(FakeClient(dispatched=app), pids=lambda: seen.pop(0))
    assert c.connect(True) is app
    assert app.Visible and c.launched_pids == [777]
    again = c.connect(True)
    assert again is app and c.client().dispatch_calls == 1
    assert c.quit_launched() == [777] and app.quit


def test_launch_times_out_with_reason():
    app = FakeApp(ready_after=10 ** 6)
    c = _connector(FakeClient(dispatched=app), timeout=3.0)
    try:
        c.connect(True)
    except com.InventorUnavailable as e:
        assert "nije postao spreman" in str(e)
    else:
        raise AssertionError("expected failure")


def test_launch_failure_gives_reason():
    c = _connector(FakeClient())
    try:
        c.connect(True)
    except com.InventorUnavailable as e:
        assert "ne može da se pokrene" in str(e)
    else:
        raise AssertionError("expected failure")

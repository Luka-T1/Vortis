import time

from core.inventor.service import InventorService


class Worker:
    def __init__(self):
        self.jobs = []

    def on_idle(self, fn):
        pass

    def submit(self, fn, launch=False):
        self.jobs.append(fn)

    def call(self, fn, launch=False, timeout=60):
        return "ok"


def make():
    s = InventorService(Worker())
    s.connected = True
    return s


def test_gesture_commands_are_dropped_while_busy():
    s = make()
    s._active = 1
    s.view_command("iso")
    s.camera("orbit", 0.1, 0.1)
    assert s.worker.jobs == [] and s._orbit == [0.0, 0.0]


def test_cooldown_after_new_part():
    s = make()
    s._run = lambda app, action, p: "done"
    s.run("new_part")
    assert s.quiet()
    s.view_command("iso")
    assert s.worker.jobs == []
    s._quiet_until = time.monotonic() - 1
    s.view_command("iso")
    assert len(s.worker.jobs) == 1


def test_undo_gesture_ignored_without_own_steps():
    s = make()
    s.doc_steps = 0
    s.view_command("undo")
    assert s.worker.jobs == []
    s.doc_steps = 2
    s.view_command("undo")
    assert len(s.worker.jobs) == 1

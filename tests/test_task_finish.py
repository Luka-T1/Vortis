import threading
import time

from core.tasks.brain import NoModel
from core.tasks.engine import TaskEngine


class Tools:
    has_web = False

    def declarations(self):
        return [{"name": "x"}]


def wait_for(check):
    end = time.monotonic() + 10
    while not check() and time.monotonic() < end:
        time.sleep(0.01)
    assert check()


def test_finish_is_remembered_when_the_quota_runs_out(tmp_path):
    asked, go, rounds, clock = threading.Event(), threading.Event(), [], {"t": time.time()}

    def ask(system, turns, declarations):
        rounds.append("last" if declarations is None else "normal")
        if len(rounds) == 1:
            asked.set()
            go.wait(10)
            raise NoModel("quota", True)
        return {"text": "the report", "calls": []}

    context = {"assistant_name": "V", "user_name": "U", "language": "en", "memory": "", "now": ""}
    eng = TaskEngine(tmp_path / "tasks", tmp_path / "reports", [], ask_fn=ask, clock=lambda: clock["t"],
                     autostart=False, tools_factory=lambda task, profile: Tools(), context_fn=lambda: context,
                     log=lambda *a: None)
    tid = eng.start("look something up")["id"]
    eng._dispatch()
    assert asked.wait(10)
    assert eng.cancel(tid, finish=True)
    go.set()
    wait_for(lambda: eng.get(tid)["status"] == "waiting_quota" and tid not in eng._flags)
    assert eng.get(tid)["wrap_up"]
    clock["t"] += 100000
    eng._dispatch()
    wait_for(lambda: eng.get(tid)["status"] == "done")
    assert rounds == ["normal", "last"] and not eng.get(tid)["wrap_up"]

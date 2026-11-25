import pytest

from core import away, focus, hold


@pytest.fixture(autouse=True)
def store(tmp_path):
    hold.use_store(tmp_path / "held.json")
    yield
    hold.use_store(tmp_path / "held.json")


def test_hold_queue_survives_reload(tmp_path):
    hold.add("Reminder: call mum.", "Call mum")
    hold.use_store(tmp_path / "held.json")
    items = hold.drain()
    assert items[0]["text"] == "Reminder: call mum." and hold.pending() == []


def test_away_lock_and_unlock_gives_catch_up():
    assert away.step(True, False) is None and away.active() and hold.active()
    hold.add("Build finished", "Operator")
    text = away.step(False, True)
    assert not away.active() and "Build finished" in text and "CATCH-UP" in text
    assert hold.pending() == []


def test_unlock_during_focus_keeps_items_for_the_break():
    hold.set_reason("focus", True)
    away.enter()
    hold.add("x")
    away.leave()
    assert len(hold.pending()) == 1
    hold.set_reason("focus", False)


class Clock:
    def __init__(self):
        self.t = 1_800_000_000.0

    def __call__(self):
        return self.t


def test_pomodoro_rounds_hold_and_release(tmp_path):
    said, clock = [], Clock()
    p = focus.Pomodoro(announce=said.append, clock=clock, log_path=tmp_path / "log.json", tick=999)
    p.start("thesis", work=25, short=5, long=15, cycles=2)
    assert hold.reasons() == ["focus"]
    hold.add("Reminder: water.", "Water")
    clock.t += 25 * 60
    p.step()
    assert "Round 1 of 2" in said[-1] and "water" in said[-1] and not hold.active()
    clock.t += 5 * 60
    p.step()
    assert "Round 2" in said[-1] and hold.active()
    clock.t += 25 * 60
    p.step()
    assert "15 minute long break" in said[-1]
    clock.t += 15 * 60
    p.step()
    assert "complete" in said[-1] and p.status()["running"] is False and p.done_today() == 2


def test_focus_block_and_stop(tmp_path):
    said, clock = [], Clock()
    p = focus.Pomodoro(announce=said.append, clock=clock, log_path=tmp_path / "log.json", tick=999)
    p.start(work=50, focus_only=True)
    assert p.status()["left_min"] == 50
    p.skip()
    assert "Focus time is over" in said[-1] and not hold.active()
    p.start()
    assert p.stop() and not hold.active()


def test_engine_holds_spoken_routines(tmp_path):
    from core.routines.engine import RoutineEngine

    class Host:
        said = []
        def ready(self): return True
        def idle_seconds(self): return 999
        def say(self, text): self.said.append(text)
        def prompt(self, text): self.said.append(text)
        def builtin(self, name, options): pass
        def log(self, text): pass

    clock = Clock()
    host = Host()
    eng = RoutineEngine(tmp_path / "r.json", host, clock=clock, autostart=False, log=lambda m: None)
    r = eng.add(name="Water", kind="say", text="Drink water.",
                trigger={"type": "time", "rule": {"type": "once", "at_ts": clock.t + 60}})
    hold.set_reason("away", True)
    clock.t += 120
    eng.tick()
    assert host.said == [] and hold.pending()[0]["text"] == "Drink water."
    assert eng.get(r["id"]) is None
    hold.set_reason("away", False)

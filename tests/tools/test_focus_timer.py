from __future__ import annotations

import pytest

from vortis.tools.focus_timer import FocusTimer, FocusTimerTool


class Clock:
    def __init__(self) -> None:
        self.now = 1_700_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def timer(tmp_path, clock):
    return FocusTimer(tmp_path / "focus.json", clock=clock)


def test_block_counts_down(timer, clock):
    timer.start(25)
    clock.now += 10 * 60
    assert timer.status()["remaining"] == pytest.approx(15 * 60)


def test_finished_block_is_logged(timer, clock):
    timer.start(25)
    clock.now += 30 * 60
    assert timer.status() is None
    assert timer.today() == pytest.approx(25)


def test_stop_counts_elapsed_time(timer, clock):
    timer.start(50)
    clock.now += 20 * 60
    assert timer.stop() == pytest.approx(20)
    assert timer.stop() == 0.0


def test_only_one_block_at_a_time(timer):
    timer.start(25)
    with pytest.raises(ValueError):
        timer.start(25)


def test_rejects_silly_lengths(timer):
    with pytest.raises(ValueError):
        timer.start(0)
    with pytest.raises(ValueError):
        timer.start(1000)


def test_state_survives_a_new_instance(tmp_path, clock):
    FocusTimer(tmp_path / "f.json", clock=clock).start(25, "thesis")
    assert FocusTimer(tmp_path / "f.json", clock=clock).status()["label"] == "thesis"


def test_tool(timer, clock):
    tool = FocusTimerTool(timer=timer)
    assert "thesis" in tool.execute(action="start", label="thesis").content
    clock.now += 5 * 60
    assert tool.execute(action="status").content == "20 min left."
    assert tool.execute(action="stop").content == "Stopped after 5 min."
    assert tool.execute(action="today").content == "Focused 5 min today."
    assert not tool.execute(action="start", minutes=-3).success

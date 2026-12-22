"""set_value / step_aside / maximize helpers (adapted from MARK 58) with fakes only.
No real window or control is touched."""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from actions import computer_control
from core import screenact, send_guard


class FakeRange:
    def __init__(self, low=0, high=100, value=10, read_only=False, stuck=False):
        self.CurrentMinimum, self.CurrentMaximum = low, high
        self.CurrentValue, self.CurrentIsReadOnly = value, read_only
        self.CurrentSmallChange = 1
        self.stuck, self.set_calls = stuck, []

    def SetValue(self, v):
        self.set_calls.append(v)
        if not self.stuck:
            self.CurrentValue = v


@pytest.fixture
def hands_on(monkeypatch):
    monkeypatch.setenv("VORTIS_SEND_ENABLED", "1")


@pytest.fixture
def hands_off(monkeypatch):
    monkeypatch.setenv("VORTIS_SEND_ENABLED", "0")


def test_set_value_sets_and_reads_back(hands_on):
    r = FakeRange()
    act = screenact.set_value(screenact.Point(1, 1, label="Volume"), 40, ranged=r)
    assert act.ok and r.set_calls == [40.0] and "set to 40" in act.detail and "read back" in act.detail


def test_set_value_clamps_to_range(hands_on):
    r = FakeRange(low=0, high=100)
    act = screenact.set_value(screenact.Point(1, 1, label="Volume"), 250, ranged=r)
    assert act.ok and r.set_calls == [100.0]
    assert "set to 100" in act.detail and "clamped from 250" in act.detail
    low = screenact.set_value(screenact.Point(1, 1), -5, ranged=r)
    assert low.ok and r.set_calls[-1] == 0.0


def test_set_value_reports_value_the_control_really_has(hands_on):
    r = FakeRange(stuck=True, value=7)
    act = screenact.set_value(screenact.Point(1, 1), 50, ranged=r)
    assert not act.ok and "now says 7" in act.error


def test_set_value_read_only_untouched(hands_on):
    r = FakeRange(read_only=True)
    assert not screenact.set_value(screenact.Point(1, 1), 5, ranged=r).ok and r.set_calls == []


def test_set_value_blocked_when_hands_off(hands_off):
    r = FakeRange()
    act = screenact.set_value(screenact.Point(1, 1), 5, ranged=r)
    assert not act.ok and act.error.startswith("Blokirano") and r.set_calls == []


def test_set_value_never_real_under_tests(hands_on):
    assert send_guard.under_test()
    act = screenact.set_value(screenact.Point(1, 1), 5)      # no fake: must not touch anything
    assert not act.ok and "tests" in act.error
    assert not screenact.set_value_by_name("Volume", 5).ok


def _stack():
    return [(1, "assistant.exe", "Vortis"), (2, "notepad.exe", "a.txt - Notepad"), (3, "code.exe", "x")]


def test_step_aside_focuses_previous_window(hands_on):
    seen = []
    ok = screenact.step_aside(windows=_stack, is_own=lambda p: p == 1,
                              focus=lambda pid, exe, title: seen.append(pid) or True)
    assert ok and seen == [2]


def test_step_aside_noop_when_user_already_elsewhere(hands_on):
    seen = []
    ok = screenact.step_aside(windows=lambda: _stack()[1:], is_own=lambda p: p == 1,
                              focus=lambda *a: seen.append(a) or True)
    assert not ok and seen == []


def test_step_aside_noop_when_previous_window_closed(hands_on):
    seen = []
    ok = screenact.step_aside(windows=_stack, is_own=lambda p: p == 1,
                              focus=lambda *a: seen.append(a) or True,
                              previous=(99, "gone.exe", "closed"))
    assert not ok and seen == []


def test_step_aside_blocked_when_hands_off(hands_off):
    seen = []
    ok = screenact.step_aside(windows=_stack, is_own=lambda p: p == 1,
                              focus=lambda *a: seen.append(a) or True)
    assert not ok and seen == []


class Probe:
    def __init__(self, own=False, can=True, share=(0.3, 0.3)):
        self.is_own, self.can_maximize, self._s, self.done = own, can, share, 0

    def size_share(self):
        return self._s

    def maximize(self):
        self.done += 1
        return True


def test_maximize_only_small_ordinary_windows(hands_on):
    p = Probe()
    assert screenact.maximize_front_if_small(probe=p) and p.done == 1
    for q in (Probe(own=True), Probe(can=False), Probe(share=(0.9, 0.9))):
        assert not screenact.maximize_front_if_small(probe=q) and q.done == 0


def test_maximize_blocked_when_hands_off(hands_off):
    p = Probe()
    assert not screenact.maximize_front_if_small(probe=p) and p.done == 0


def test_tool_routes_set_value_and_back(hands_on, monkeypatch):
    calls = []
    monkeypatch.setattr(screenact, "set_value_by_name",
                        lambda name, v: calls.append((name, v)) or screenact.Act(True, "set_value", detail="ok"))
    monkeypatch.setattr(screenact, "step_aside", lambda: calls.append("back") or True)
    out = computer_control.computer_control({"action": "set_value", "target": "Volume", "value": "30"})
    assert calls[0] == ("Volume", 30.0) and "set_value" in out
    assert "Returned" in computer_control.computer_control({"action": "back"})
    assert "numeric" in computer_control.computer_control({"action": "set_value", "target": "x"})


def test_tool_actions_blocked_when_hands_off(hands_off, monkeypatch):
    monkeypatch.setattr(screenact, "set_value_by_name", lambda *a: pytest.fail("reached"))
    monkeypatch.setattr(screenact, "step_aside", lambda: pytest.fail("reached"))
    for a in ("set_value", "back"):
        assert a in computer_control.HANDS
        assert computer_control.computer_control({"action": a, "target": "V", "value": 1}).startswith("Blokirano")

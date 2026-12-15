import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from hypothesis import given, settings, strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import selftests
from core.formula import steering, voice
from plugins import self_test
from scripts import check_new_modules


@pytest.fixture(autouse=True)
def private(tmp_path, monkeypatch):
    monkeypatch.setattr(selftests, "REPORTS", tmp_path)


def fake(text, code):
    seen = {}

    def runner(cmd, **more):
        seen.update(cmd=cmd, **more)
        return SimpleNamespace(stdout=text, stderr="", returncode=code)
    return runner, seen


@pytest.mark.parametrize("said, area", [
    ("testiraj prikaz", "display"), ("testiraj logiku", "logic"), ("testiraj gestove", "gestures"),
    ("testiraj glas", "voice"), ("testiraj poruke", "messages"), ("testiraj formulu", "formula"),
    ("testiraj sve", "all"), ("testiraj", "")])
def test_spoken_areas(said, area):
    assert selftests.area_of_text(said) == area


def test_run_keeps_sending_off_and_records_the_seed():
    runner, seen = fake("5 passed in 1.0s", 0)
    out = selftests.run("formula", seed=42, runner=runner)
    assert out.ok and out.passed == 5 and "sve je u redu" in out.text()
    assert seen["env"]["VORTIS_SEND_ENABLED"] == "0" and "--hypothesis-seed=42" in seen["cmd"]
    assert "seed 42" in out.path.read_text(encoding="utf-8")


def test_no_result_is_never_called_a_pass():
    out = selftests.run("voice", runner=fake("no tests ran", 5)[0])
    assert not out.ok and "nije pouzdan" in out.text()


def test_week_covers_every_area_and_sunday_runs_all():
    week = [selftests.todays_area(date(2026, 12, 14 + i)) for i in range(7)]
    assert set(week) == set(selftests.AREAS) | {"all"} and week[6] == "all"


def test_only_a_failure_is_reported():
    sent = []
    selftests.daily(report=lambda *a: sent.append(a), runner=fake("3 passed in 1s", 0)[0])
    assert sent == []
    selftests.daily(report=lambda *a: sent.append(a),
                    runner=fake("FAILED tests/test_x.py::test_y - boom\n1 failed, 2 passed in 1s", 1)[0])
    assert sent[0][0] == "bug_report" and "tests/test_x.py::test_y" in sent[0][2]


def test_voice_tool_asks_when_the_area_is_unclear():
    assert "prikaz" in self_test.run({"text": "testiraj"})


def test_new_module_without_a_test_is_named():
    assert check_new_modules.missing(["core/abc.py", "core/known.py", "README.md"], {"t": "from core import known"}) == ["core/abc.py"]


@given(st.floats(min_value=-500, max_value=500, allow_nan=False))
@settings(max_examples=80, deadline=None)
def test_any_spoken_number_is_read_back(value):
    text = f"{value:.2f}"
    assert voice.number(text.replace(".", ",")) == pytest.approx(float(text))


@given(st.floats(min_value=1, max_value=40), st.floats(min_value=1200, max_value=2500), st.floats(min_value=900, max_value=1500))
@settings(max_examples=80, deadline=None)
def test_ideal_outer_wheel_always_turns_less(inner, base, width):
    outer = steering.ideal_outer(inner, base, width)
    assert 0 < outer < inner
    assert steering.percent(inner, outer, base, width) == pytest.approx(100, abs=1e-6)

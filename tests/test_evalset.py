import asyncio
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest

from core import toolguard, weather_met
from core.evalset import metrics

ROOT = Path(__file__).resolve().parents[1]


def test_every_case_of_the_eval_set_passes(tmp_path):
    env = {**__import__("os").environ, "HOME": str(tmp_path), "USERPROFILE": str(tmp_path)}
    got = subprocess.run([sys.executable, str(ROOT / "scripts" / "eval_vortis.py")], env=env, cwd=str(ROOT),
                         capture_output=True, text=True, encoding="utf-8", timeout=120)
    assert got.returncode == 0, got.stdout + got.stderr


def test_a_hung_read_is_reported_and_a_write_is_not_cut_off(monkeypatch):
    monkeypatch.setitem(toolguard.LIMITS, "web_search", 0.01)
    monkeypatch.setattr(toolguard, "FILE_LIMIT", 0.01)

    async def slow():
        await asyncio.sleep(0.05)
        return "done"

    assert asyncio.run(toolguard.bounded("web_search", {}, slow())).startswith("Tool 'web_search' failed:")
    assert asyncio.run(toolguard.bounded("file_controller", {"action": "find"}, slow())).startswith("Tool ")
    assert asyncio.run(toolguard.bounded("file_controller", {"action": "move"}, slow())) == "done"


class _Answer:
    status, headers = 200, {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return b"{}"


@pytest.mark.parametrize("fails, works", [(1, True), (2, False)])
def test_the_weather_fetch_is_tried_once_more(monkeypatch, fails, works):
    left = [fails]

    def urlopen(req, timeout):
        if left[0]:
            left[0] -= 1
            raise urllib.error.URLError("reset")
        return _Answer()

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr(weather_met.time, "sleep", lambda s: None)
    monkeypatch.setattr(weather_met, "weather_ua", lambda: "test")
    if works:
        assert weather_met._weather_fetch("https://example.invalid", {})[0] == 200
    else:
        with pytest.raises(urllib.error.URLError):
            weather_met._weather_fetch("https://example.invalid", {})


def test_the_baseline_names_what_fails_and_what_is_slow(tmp_path, monkeypatch):
    monkeypatch.setattr(metrics.latency, "DIR", tmp_path)
    metrics.latency.record("tool", "web_search", __import__("time").monotonic(), ok=False)
    text = metrics.baseline(days=1)
    assert "tool:web_search" in text and "100%" in text

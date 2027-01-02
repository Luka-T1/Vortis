from __future__ import annotations

import threading
import time

import pytest

from providers import llm_claude_account


def test_the_reaper_keeps_its_pause_when_sleep_is_replaced(monkeypatch):
    runs = []
    monkeypatch.setattr(time, "sleep", lambda s: None)
    monkeypatch.setattr(llm_claude_account, "close_spare", lambda: runs.append(1) or 0)
    threading.Thread(target=llm_claude_account._reap, daemon=True).start()
    threading.Event().wait(0.3)
    assert runs == []


def test_the_system_meter_keeps_its_pause_when_sleep_is_replaced(monkeypatch):
    pytest.importorskip("PyQt6")
    from gui import metrics

    runs = []
    monkeypatch.setattr(time, "sleep", lambda s: None)

    class Meter(metrics._SysMetrics):
        def _update(self):
            runs.append(1)

    meter = Meter()
    threading.Event().wait(0.3)
    meter._running = False
    assert len(runs) == 1

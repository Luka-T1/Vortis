from __future__ import annotations

from core import duet_bridge, duet_selftest, duet_status


def start(notify=None, interval: float = duet_bridge.POLL_SECONDS):
    duet_bridge.on_answer[:] = [duet_status.record]
    duet_bridge.on_poll[:] = [lambda: duet_selftest.check()]
    return duet_bridge.start(notify, interval)

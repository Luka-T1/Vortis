import threading
import time
from types import SimpleNamespace

import main

Live = next(v for v in vars(main).values() if isinstance(v, type) and hasattr(v, "_wait_spoken"))


def _run(fake, **kw):
    began = time.monotonic()
    Live._wait_spoken(fake, step=0.01, **kw)
    return time.monotonic() - began


def test_waits_until_the_part_is_spoken():
    fake = SimpleNamespace(_interrupted=False, _interrupted_until=float("inf"), _is_speaking=False)
    threading.Timer(0.05, lambda: setattr(fake, "_is_speaking", True)).start()
    threading.Timer(0.4, lambda: setattr(fake, "_is_speaking", False)).start()
    assert _run(fake) >= 0.35


def test_returns_at_once_when_interrupted():
    assert _run(SimpleNamespace(_interrupted=True, _interrupted_until=float("inf"), _is_speaking=True)) < 0.2


def test_does_not_hang_without_sound():
    assert _run(SimpleNamespace(_interrupted=False, _interrupted_until=float("inf"), _is_speaking=False), start=0.1) < 1.0

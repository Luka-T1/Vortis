"""The microphone level as the HUD shows it: steady room noise counts as silence.

Only the picture uses this. Speech recognition gets the untouched audio."""
from __future__ import annotations

import time
from collections import deque

WINDOW_S = 4.0
RATIO = 2.5
CEILING = 0.12      # a constant sound louder than this is never hidden


class NoiseGate:
    def __init__(self):
        self._seen: deque = deque()

    def __call__(self, level: float, now: float | None = None) -> float:
        now = time.monotonic() if now is None else now
        level = float(level)
        while self._seen and now - self._seen[0][0] > WINDOW_S:
            self._seen.popleft()
        while self._seen and self._seen[-1][1] >= level:
            self._seen.pop()
        self._seen.append((now, level))
        quietest = self._seen[0][1]
        return 0.0 if level <= min(CEILING, quietest * RATIO) else level

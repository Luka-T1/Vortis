"""Has the camera picture changed since the last one that was used? Cheap enough to ask for every frame."""
from __future__ import annotations

import time

SIZE = (80, 45)
STEP = 18          # grey levels a spot must change by; camera noise stays below it after averaging
SHARE = 0.004      # part of the picture that must change; a hand at arm's length covers far more


class Stillness:
    def __init__(self, refresh: float):
        self.refresh = refresh
        self._last = None
        self._at = 0.0

    def reset(self) -> None:
        self._last = None

    def moved(self, frame, now: float | None = None) -> bool:
        """True when the picture is worth using, which also makes it the one to compare with."""
        import cv2

        now = time.monotonic() if now is None else now
        small = cv2.cvtColor(cv2.resize(frame, SIZE, interpolation=cv2.INTER_AREA), cv2.COLOR_BGR2GRAY)
        if self._last is not None and now - self._at < self.refresh:
            changed = cv2.countNonZero(cv2.threshold(cv2.absdiff(small, self._last), STEP, 255, cv2.THRESH_BINARY)[1])
            if changed < SHARE * small.size:
                return False
        self._last, self._at = small, now
        return True

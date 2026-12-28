"""Which hand is which between frames, and how often to look for a second one.

MediaPipe lists hands in no promised order and now and then reports the same
hand twice or a hand that is not there. Everything after it reads hands[0] as
the working hand and lets a second hand cancel a pinch, so both are settled here.
"""
from __future__ import annotations

import math
from typing import Optional

PALM = (0, 5, 9, 13, 17)
SAME = 0.6                # palm centres closer than this many palm sizes are one hand
CONFIRM = 2               # frames in a row a second hand must be seen before it counts


def _palm(points, aspect: float) -> tuple:
    """(x, y, size) of the palm, all in picture widths."""
    x = sum(points[i][0] for i in PALM) / len(PALM)
    y = sum(points[i][1] for i in PALM) / len(PALM) / aspect
    size = math.hypot(points[0][0] - points[9][0], (points[0][1] - points[9][1]) / aspect)
    width = math.hypot(points[5][0] - points[17][0], (points[5][1] - points[17][1]) / aspect)
    return x, y, max(size, 1.25 * width, 1e-6)


class HandOrder:
    def __init__(self):
        self._first: Optional[tuple] = None
        self._extra = 0

    @staticmethod
    def distinct(hands: list, aspect: float = 1.0) -> list:
        """The hands without doubles; of two readings of one hand the earlier stays."""
        kept: list = []
        out = []
        for hand in hands:
            x, y, size = _palm(hand[0], aspect)
            if all(math.hypot(x - kx, y - ky) > SAME * max(size, ks) for kx, ky, ks in kept):
                kept.append((x, y, size))
                out.append(hand)
        return out

    def sort(self, hands: list, aspect: float = 1.0) -> list:
        """The same hands with the one followed so far first, without doubles,
        and without a second hand until it has been seen CONFIRM times in a row."""
        if not hands:
            self._first, self._extra = None, 0
            return []
        if self._first is not None:
            fx, fy, _ = self._first

            def far(hand) -> float:
                x, y, _ = _palm(hand[0], aspect)
                return math.hypot(x - fx, y - fy)

            hands = sorted(hands, key=far)
        hands = self.distinct(hands, aspect)
        self._first = _palm(hands[0][0], aspect)
        self._extra = self._extra + 1 if len(hands) > 1 else 0
        return hands if self._extra >= CONFIRM else hands[:1]


class HandWatch:
    """Which recogniser a frame needs. The two-hand one searches the whole picture
    for the missing hand on every frame while only one is in view, about twice the
    work for the same landmarks. So one hand is followed by the one-hand
    recogniser, a second hand is looked for every EVERY frames, and the two-hand
    one runs while there are two."""

    EVERY = 5
    KEEP = 1.0            # seconds the two-hand recogniser stays on after the second hand left

    def __init__(self):
        self._n = 0
        self._had = 0
        self._two_at: Optional[float] = None

    def two(self, now: float) -> bool:
        return self._two_at is not None and now - self._two_at <= self.KEEP

    def look(self) -> bool:
        return self._had > 0 and self._n % self.EVERY == 0

    def saw(self, count: int, now: float) -> None:
        self._n = 0 if count and not self._had else self._n + 1
        self._had = count
        if count > 1:
            self._two_at = now

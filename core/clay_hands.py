"""Two pinched hands on the modelling desk: where each one is, for the HUD to stretch a body by."""
from __future__ import annotations

import time
from typing import Callable, Optional

from core.gesture_modes import pinch_amount, to_unit
from core.pinch import squared

PINCH_ON, PINCH_OFF = 0.62, 0.35
GRACE = 0.3        # a hand the camera loses for a moment has not let go


class TwoHands:
    def __init__(self, is_open: Callable[[], bool], send: Callable[[Optional[list]], None],
                 aspect: Callable[[], float] = lambda: 1.0):
        self.is_open, self.send, self.aspect = is_open, send, aspect
        self._held = False
        self._seen = 0.0

    def __call__(self, hands: list, now: Optional[float] = None) -> None:
        now = time.monotonic() if now is None else now
        need = PINCH_OFF if self._held else PINCH_ON
        wide = self.aspect()
        if self.is_open() and len(hands) >= 2 and all(pinch_amount(squared(h[0], wide)) > need for h in hands[:2]):
            self._held, self._seen = True, now
            pair = sorted(((h[0][4][0] + h[0][8][0]) / 2, (h[0][4][1] + h[0][8][1]) / 2) for h in hands[:2])
            self.send([round(c, 4) for p in pair for c in to_unit(*p)])
        elif self._held and (now - self._seen > GRACE or not self.is_open()
                             or len(hands) >= 2):
            self.release()

    def release(self) -> None:
        if self._held:
            self._held = False
            self.send(None)


def install(router) -> None:
    from core import clay
    from core.hud_state import STATE

    router.both = TwoHands(clay.is_open, lambda pair: STATE.update(clay_two=pair), lambda: router.aspect)

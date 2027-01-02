from __future__ import annotations

import threading
import time
from collections import deque

LOUD = 0.06
OVER_NOISE = 2.0
NOISE_Q = 0.2
NOISE_BLOCKS = 150
NOISE_MIN = 30
START_BLOCKS = 3
GAP_S = 0.6

WRITTEN_S = 0.2
LISTEN_S = 0.6
SURE_BLOCKS = 4
SLOW_DRAIN_S = 3.2
KEEP_BLOCKS = 80
OVERDUE_S = 0.5
COOL_S = 1.0
COOL_MAX_S = 3.0
PROBES = 2
PROBE_REST_S = 60.0

USER = "user"
ECHO = "echo"


class Floor:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.levels: deque[float] = deque(maxlen=NOISE_BLOCKS)
        self.run = 0
        self.last = float("-inf")

    def bar(self) -> float:
        levels = sorted(self.levels)
        if len(levels) < NOISE_MIN:
            return LOUD
        return max(LOUD, OVER_NOISE * levels[int(len(levels) * NOISE_Q)])

    def hear(self, level: float) -> None:
        loud = level >= self.bar()
        self.levels.append(float(level))
        self.run = self.run + 1 if loud else 0
        if self.run >= START_BLOCKS or (loud and self.taken()):
            self.last = self.clock()

    def taken(self) -> bool:
        return self.clock() - self.last < GAP_S

    def clear(self) -> None:
        self.run, self.last = 0, float("-inf")


class Hold:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.active = False
        self.won = False
        self.blocks: deque[bytes] = deque(maxlen=KEEP_BLOCKS)
        self.votes = 0
        self.listen_at = 0.0
        self.end_at = 0.0
        self.ready_at = float("-inf")
        self.misses = 0

    def ready(self) -> bool:
        return not self.active and self.clock() >= self.ready_at

    def may_probe(self) -> bool:
        if self.misses >= PROBES and self.clock() - self.ready_at > PROBE_REST_S:
            self.misses = 0
        return self.misses < PROBES and self.ready()

    def begin(self, blocks, tail: float, slow: bool = False) -> None:
        now = self.clock()
        with self.lock:
            self.blocks.clear()
            self.blocks.extend(blocks)
            self.votes = 0
            self.listen_at = now + (max(tail, SLOW_DRAIN_S) if slow else tail + WRITTEN_S)
            self.end_at = self.listen_at + LISTEN_S
            self.won, self.active = False, True

    def feed(self, block: bytes, voice: bool) -> str:
        with self.lock:
            if not self.active:
                return ""
            if self.won:
                self.blocks.append(block)
                return ""
            now = self.clock()
            self.blocks.append(block)
            if now >= self.listen_at and voice:
                self.votes += 1
            if self.votes >= SURE_BLOCKS:
                self.won, self.misses = True, 0
                return USER
            if now >= self.end_at:
                self._miss(now)
                return ECHO
            return ""

    def overdue(self) -> bool:
        with self.lock:
            now = self.clock()
            if not self.active or now < self.end_at + OVERDUE_S:
                return False
            self._miss(now)
            return True

    def _miss(self, now: float) -> None:
        self.active = False
        self.blocks.clear()
        self.ready_at = now + min(COOL_MAX_S, COOL_S * 2 ** self.misses)
        self.misses += 1

    def take(self) -> list[bytes]:
        with self.lock:
            out = list(self.blocks)
            self.blocks.clear()
            return out

    def drop(self) -> None:
        with self.lock:
            self.active = False
            self.blocks.clear()

    def forget(self) -> None:
        self.misses = 0
        self.ready_at = float("-inf")

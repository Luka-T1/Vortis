from __future__ import annotations

import threading
import time
from collections import deque
from difflib import SequenceMatcher

from core.basics.wording import fold

SPOKEN_S = 120.0
HEARD_S = 8.0
PAUSE_S = 60.0
BURST = 3
BURST_S = 20.0
ALIKE = 0.75
SHARE = 0.75
SLACK = 2
MIN_WORD = 3
LONG_WORD = 5


def words(text: str) -> list[str]:
    plain = "".join(c if c.isalnum() else " " for c in fold(text))
    return [w.replace("c", "k") for w in plain.split() if len(w) >= MIN_WORD]


def alike(heard: str, said: str) -> bool:
    if heard == said:
        return True
    if min(len(heard), len(said)) < LONG_WORD:
        return False
    return said.startswith(heard) or SequenceMatcher(None, heard, said).ratio() >= ALIKE


def follows(got: list[str], spoken: list[str]) -> bool:
    span = len(got) + SLACK
    for start in range(len(spoken)):
        at, hits = 0, 0
        window = spoken[start:start + span]
        for word in got:
            for k in range(at, len(window)):
                if alike(word, window[k]):
                    at, hits = k + 1, hits + 1
                    break
        if hits >= SHARE * len(got):
            return True
    return False


class SelfEcho:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.spoken: deque[tuple[float, str]] = deque()
        self.cuts: deque[float] = deque()
        self.raw = ""
        self.cut_at = float("-inf")
        self.paused_until = float("-inf")
        self.doubt = False

    def said(self, text: str) -> None:
        now = self.clock()
        with self.lock:
            self.spoken.extend((now, w) for w in words(text))
            while self.spoken and now - self.spoken[0][0] > SPOKEN_S:
                self.spoken.popleft()

    def allowed(self) -> bool:
        return self.clock() >= self.paused_until

    def pause(self, own: bool = False) -> None:
        self.doubt = own and not self.allowed()
        self.paused_until = self.clock() + PAUSE_S
        self.cuts.clear()

    def barged(self) -> None:
        now = self.clock()
        self.cut_at, self.raw = now, ""
        self.cuts.append(now)
        while self.cuts and now - self.cuts[0] > BURST_S:
            self.cuts.popleft()
        if len(self.cuts) >= BURST:
            self.pause()

    def collect(self, raw: str) -> str:
        if self.clock() - self.cut_at > HEARD_S:
            return ""
        self.raw += raw
        return self.raw

    def own(self) -> bool:
        got: list[str] = []
        for w in words(self.raw):
            if not got or got[-1] != w:
                got.append(w)
        if not got:
            return False
        now = self.clock()
        with self.lock:
            spoken = [w for t, w in self.spoken if now - t <= SPOKEN_S]
        if not follows(got, spoken):
            return False
        self.raw = ""
        self.pause(own=True)
        return True

    def heard(self, raw: str) -> bool:
        return bool(self.collect(raw)) and self.own()

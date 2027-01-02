from __future__ import annotations

import re
import time

from core.basics.wording import words

HOLD_S = 600.0
RECENT_S = 5.0
PAUSE_S = 2.0
MAX_WORDS = 7
NOTE = "The user told you to stop. Nothing was done. Say nothing and wait for the next request."

_STOP = re.compile(
    r"^(?:stop|stani(?:te)?|prestani(?:te)?|prekini(?:te)?|dosta|dovoljno|tisina|cuti(?:te)?|ucuti(?:te)?|umukni|"
    r"zaustavi(?:te)? se|smiri se|utihni|enough|quiet|silence|shut up|be quiet|hush|"
    r"(?:prestani|prekini) (?:da )?(?:pricas|pricati|govoris|govoriti)|(?:prestani|prekini) (?:sa )?pricom|"
    r"ne (?:pricaj|govori)|nemoj (?:vise )?(?:da )?(?:pricas|pricati|govoris|govoriti)|"
    r"stop (?:talking|speaking)|(?:that is|thats) enough)$")
_AROUND = {"vortis", "vortise", "vortex", "fortis", "jarvis", "jarvise", "dzarvis", "dzarvise", "hej", "hey", "e", "ej", "ok", "okej", "okay",
           "molim", "te", "vas", "please", "sad", "sada", "odmah", "now", "ser", "bre", "ajde", "hajde", "vec", "vise", "hvala", "je", "to",
           "just"}


def is_stop(text: str) -> bool:
    tokens = words(text)
    if not tokens or len(tokens) > MAX_WORDS:
        return False
    if _STOP.match(" ".join(tokens)):
        return True
    kept = [t for t in tokens if t not in _AROUND]
    once = [t for i, t in enumerate(kept) if i == 0 or t != kept[i - 1]]
    joined = " ".join(once)
    return bool(once) and (bool(_STOP.match(joined)) or all(_STOP.match(t) for t in once))


class Hush:
    def __init__(self, clock=time.monotonic):
        self._clock = clock
        self._until = 0.0
        self._cut_speech = False
        self._piece: list[str] = []
        self._piece_at = 0.0
        self._piece_reply = 0.0
        self.spoke_at = float("-inf")

    def on(self) -> bool:
        return self._clock() < self._until

    def start(self, speaking: bool = False) -> None:
        if not self.on():
            self._cut_speech = speaking or self._clock() - self.spoke_at < RECENT_S
        self._until = self._clock() + HOLD_S

    def end(self) -> bool:
        was, self._until = self.on(), 0.0
        self._cut_speech = False
        return was

    def quiet(self) -> None:
        self.spoke_at = self._clock()

    def refuses_tools(self) -> bool:
        return self.on() and self._cut_speech

    def heard(self, raw: str, replied_at: float = 0.0) -> bool:
        now = self._clock()
        if now - self._piece_at > PAUSE_S or replied_at > self._piece_reply:
            self._piece = []
        self._piece.append(str(raw))
        self._piece_at, self._piece_reply = now, replied_at
        if self.on() and not set(words("".join(self._piece))) - _AROUND:
            return True
        return is_stop("".join(self._piece)) or is_stop(" ".join(self._piece))

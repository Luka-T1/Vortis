from __future__ import annotations

import re
import time
from collections import deque

WINDOW = 90.0

# English phrases first; the Serbian (Latin and Cyrillic) alternatives after them are accepted spoken aliases.
_ASK = re.compile(
    r"shut|turn (?:yourself |it )?off|power (?:off|down)|switch off|\bquit\b|\bexit\b|close (?:yourself|jarvis|vortis|the app)"
    r"|good ?bye|\bbye\b|good ?night|that'?s all|\bugasi|\bgasi|izgasi|isklju[cč]i|zatvori se|zatvori (?:jarvis|vortis|aplikaciju)"
    r"|do ?vi[dđ]enja|laku no[cć]|zbogom|\bćao\b|\bcao\b|kraj rada|угаси|гаси|искључи|довиђења|лаку ноћ",
    re.IGNORECASE,
)


class Heard:
    def __init__(self, window: float = WINDOW):
        self.window = window
        self.items: deque = deque(maxlen=40)

    def add(self, text: str, now: float | None = None) -> None:
        if text:
            self.items.append((time.monotonic() if now is None else now, str(text)))

    def asked_to_quit(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        recent = " ".join(t for at, t in self.items if now - at <= self.window)
        return bool(_ASK.search(recent))

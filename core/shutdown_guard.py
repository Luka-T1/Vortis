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


_TYPE = re.compile(
    r"\btyp(?:e|ing)\b|\bpress\b|\bconfirm|\bsend\b|\bsubmit\b|pritisn|potvrd|po[sš]alj|\bwrit(?:e|ing)\b|\benter\b|\bpaste\b|\bfill\b|\bput\b|\bsearch\b|dictat|\bspell"
    r"|kuca|kucn|pi[sš]i|pisa|unes|unos|upi[sš]|diktir|nalepi|zalepi|popuni|stavi|dodaj|pretra[zž]|tra[zž]i|potra[zž]i"
    r"|куца|пиши|унес|упиш|диктир|налепи|попуни|стави|додај|претраж|тражи",
    re.IGNORECASE,
)
TYPING = {"type_text", "write_on_screen", "type", "write", "paste", "enter"}


def types(args: dict) -> bool:
    """Puts text or a confirmation into whatever window is open."""
    action = str(args.get("action") or "").strip().lower().replace(" ", "_")
    key = str(args.get("value") or args.get("key") or "").strip().lower()
    return action in TYPING or (action == "press_key" and key in ("enter", "return"))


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

    def asked_to_type(self, now: float | None = None) -> bool:
        """The model once typed its own notes into the open window after "what time is it".
        With nothing heard lately the request came another way (phone, typed, gesture) and is let through."""
        now = time.monotonic() if now is None else now
        recent = [t for at, t in self.items if now - at <= self.window]
        return not recent or bool(_TYPE.search(" ".join(recent)) or _TYPE.search("".join(recent)))

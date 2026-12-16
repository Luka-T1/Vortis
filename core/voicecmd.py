from __future__ import annotations

import re

from core import power

MAX_WORDS = 6
DEEP_SLEEP = "deep_sleep"   # sleep with the microphone off too
STOP_ALL = "stop_all"     # not a power event: core.sensors.stop_all()

# Wake-name spellings: English first; the rest are Serbian/Cyrillic spoken aliases.
_NAME = r"(?:vortis|vortiš|vortex|fortis|jarvis|jarvise|džarvis|džarvise|dzarvis|dzarvise|джарвис|џарвис|џарвисе|жарвис)"
# "molim te", "molim", "odmah", "sada" are spoken Serbian aliases of please/now.
_POLITE = r"(?:please|molim te|molim|now|odmah|sada)"

# Voice command phrases. English entries come first; the Serbian entries after them are accepted spoken aliases.
_COMMANDS = {
    power.MUTE: (
        r"mute(?: yourself| the mic(?:rophone)?)?", r"stop listening", r"go mute",
        r"utišaj se", r"utisaj se", r"isključi mikrofon", r"iskljuci mikrofon", r"prestani da slušaš",
        r"prestani da slusas", r"ne slušaj", r"ne slusaj",
    ),
    power.UNMUTE: (
        r"unmute(?: yourself| the mic(?:rophone)?)?", r"start listening",
        r"uključi mikrofon", r"ukljuci mikrofon", r"slušaj", r"slusaj", r"počni da slušaš", r"pocni da slusas",
    ),
    power.SLEEP: (
        r"go to sleep", r"sleep", r"sleep mode", r"go to standby", r"standby",
        r"idi na spavanje", r"spavaj", r"odmori", r"idi spavaj", r"režim spavanja", r"rezim spavanja",
    ),
    DEEP_SLEEP: (r"deep sleep", r"dubok san", r"idi u dubok san", r"duboko spavaj"),
    STOP_ALL: (
        r"stop all", r"stop everything", r"stop all sensors", r"stop watching",
        r"turn everything off", r"privacy stop",
    ),
    power.RESTART: (
        r"restart(?: yourself)?", r"reboot(?: yourself)?",
        r"restartuj se", r"resetuj se", r"pokreni se ponovo", r"ponovo se pokreni",
    ),
}

_PATTERNS = {
    event: re.compile(
        rf"^(?:hey |ok |okay )?{_NAME}[\s,.!]*(?:{_POLITE}[\s,.!]*)?(?:{'|'.join(words)})"
        rf"(?:[\s,.!]*{_POLITE})?[\s,.!?]*$",
        re.IGNORECASE,
    )
    for event, words in _COMMANDS.items()
}


def normalize(text: str) -> str:
    return " ".join(str(text or "").lower().replace("-", " ").split())


def parse(text: str) -> str | None:
    t = normalize(text)
    if not t or len(t.split()) > MAX_WORDS:
        return None
    for event, pattern in _PATTERNS.items():
        if pattern.match(t):
            return event
    return None

from __future__ import annotations

import re

MAX_WORDS = 7

_EN = (
    r"shut (?:yourself |it |everything )?down", r"shutdown", r"turn (?:yourself |it )?off",
    r"power (?:yourself |it )?(?:off|down)", r"switch (?:yourself |it )?off",
    r"quit", r"exit", r"close yourself", r"stop and shut down",
)
# Serbian entries (Latin and Cyrillic) are accepted spoken aliases of the English phrases above.
_SR = (
    r"isključi se", r"iskljuci se", r"ugasi se", r"izgasi se", r"gasi se", r"ugasi jarvisa",
    r"искључи се", r"угаси се", r"изгаси се", r"гаси се", r"угаси јарвиса",
)
# Filler words that may surround a phrase; "molim te", "odmah", "sada" and the Cyrillic names are spoken Serbian aliases.
_FILLER = r"(?:jarvis|jarvise|јарвис|јарвисе|please|molim te|molim|hey|ok|okay|now|odmah|sada|immediately|just|stani|stop|and|i)"
_PATTERN = re.compile(
    rf"^(?:{_FILLER}[\s,.!]*)*(?:{'|'.join(_EN + _SR)})(?:[\s,.!]*{_FILLER})*[\s,.!?]*$",
    re.IGNORECASE,
)


EXIT_LIMIT = 5.0


def exit_now(code: int = 0) -> None:
    import atexit
    import os
    import sys
    import threading

    # Same as the normal exit in main.py: PortAudio's own exit handler would terminate the audio
    # library while the mic and speaker streams are still open in other threads, which crashes the
    # process natively (0x80000003). The streams die with the process anyway.
    sd = sys.modules.get("sounddevice")
    if sd is not None and hasattr(sd, "_exit_handler"):
        atexit.unregister(sd._exit_handler)
    guard = threading.Timer(EXIT_LIMIT, os._exit, args=(code,))
    guard.daemon = True
    guard.start()
    try:
        atexit._run_exitfuncs()
    except Exception:
        pass
    try:
        sys.stdout.flush()
        sys.stderr.flush()
    except Exception:
        pass
    os._exit(code)


def is_kill(text: str) -> bool:
    t = " ".join(str(text or "").lower().split())
    if not t or len(t.split()) > MAX_WORDS:
        return False
    return bool(_PATTERN.match(t))

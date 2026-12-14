from __future__ import annotations

import re
import threading
from pathlib import Path

from core import duet_bridge

LIMIT = 1200
BRAND = ("brand-kit/BRAND-KIT.md", "Kratko za prompt")
PROFILE = ("second-brain/PROFIL.md", "Kontekst za Vortis")

_lock = threading.Lock()
_cache: dict[str, tuple[float, str]] = {}
_HEADING = re.compile(r"^#{1,6}\s+(?:\d+[.)]\s*)?(.*?)\s*$")


def extract(text: str, heading: str, limit: int = LIMIT) -> str:
    wanted = heading.casefold()
    lines = text.splitlines()
    start = None
    for index, line in enumerate(lines):
        found = _HEADING.match(line)
        if found and found.group(1).casefold() == wanted:
            start = index + 1
            break
    if start is None:
        return ""
    section: list[str] = []
    fenced: list[str] | None = None
    for line in lines[start:]:
        if line.lstrip().startswith("```"):
            if fenced is None:
                fenced = []
                continue
            section = fenced
            break
        if fenced is not None:
            fenced.append(line)
        elif _HEADING.match(line):
            break
        else:
            section.append(line)
    else:
        if fenced is not None:
            section = fenced
    return "\n".join(section).strip()[:limit].strip()


def _load(spec: tuple[str, str]) -> str:
    base = duet_bridge.duet_dir()
    if base is None:
        return ""
    path = base / spec[0]
    key = str(path)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return ""
    with _lock:
        cached = _cache.get(key)
        if cached and cached[0] == mtime:
            return cached[1]
    try:
        value = extract(path.read_text(encoding="utf-8"), spec[1])
    except (OSError, UnicodeDecodeError):
        return ""
    with _lock:
        _cache[key] = (mtime, value)
    return value


def brand_block() -> str:
    return _load(BRAND)


def profile_block() -> str:
    return _load(PROFILE)


def profile_note() -> str:
    text = profile_block()
    return f"About the user, from his Duet profile (follow this):\n{text}" if text else ""


def brand_note() -> str:
    text = brand_block()
    return f"Brand kit rules for anything written in his name (follow them):\n{text}" if text else ""

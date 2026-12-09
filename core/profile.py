"""The user's own profile, read from ~/.vortis/profile.md and handed to every model."""
from __future__ import annotations

from pathlib import Path

PROFILE_PATH = Path.home() / ".vortis" / "profile.md"
_cache: tuple[float, str] = (-1.0, "")


def load(limit: int = 4000) -> str:
    global _cache
    try:
        mtime = PROFILE_PATH.stat().st_mtime
    except OSError:
        return ""
    if mtime != _cache[0]:
        try:
            text = PROFILE_PATH.read_text(encoding="utf-8").strip()
        except OSError:
            text = ""
        _cache = (mtime, text[:limit])
    return _cache[1]


def block() -> str:
    text = load()
    return f"About the user (follow this):\n{text}" if text else ""

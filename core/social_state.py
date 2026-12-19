"""Small JSON state under ~/.vortis for the read-only social monitoring."""
from __future__ import annotations

import json
import os
import threading
import unicodedata
from pathlib import Path

HOME = Path.home() / ".vortis"
_lock = threading.RLock()


def load(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save(path: Path, data: dict) -> bool:
    path = Path(path)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, path)
        return True
    except OSError:
        return False


def clean(value, limit: int = 140) -> str:
    """Text from a network is data: no control characters, no markup brackets."""
    text = unicodedata.normalize("NFC", str(value or ""))
    text = "".join(" " if ch.isspace() else ch for ch in text if not unicodedata.category(ch).startswith("C") or ch.isspace())
    text = text.translate(dict.fromkeys(map(ord, "<>`{}\\")))
    return " ".join(text.split())[:limit].strip()

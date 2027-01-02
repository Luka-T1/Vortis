from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
KEYS_FILE = Path.home() / ".vortis" / "cloud-keys.env"

ENV_FILES = (ROOT / ".env", KEYS_FILE)


def _read_env_value(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if value:
        return value
    for path in ENV_FILES:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            key, sep, raw = line.partition("=")
            if sep and key.strip() == name:
                return raw.strip().strip('"').strip("'")
    return ""


def duet_dir() -> Path | None:
    raw = _read_env_value("DUET_DIR")
    return Path(raw).expanduser() if raw else None

from __future__ import annotations

import re
import unicodedata

NAME_LIMIT = 40
_MARKUP = re.compile(r"[`<>\[\]{}\\]")


def display_name(value, limit: int = NAME_LIMIT) -> str:
    text = unicodedata.normalize("NFC", str(value or ""))
    text = "".join(" " if ch.isspace() else ch for ch in text)
    text = "".join(ch for ch in text if not unicodedata.category(ch).startswith("C"))
    text = _MARKUP.sub("", text)
    return " ".join(text.split())[:limit].strip()

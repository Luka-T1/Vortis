"""Work a weak local model must never do: code, repairs and writing."""
from __future__ import annotations

import re
import unicodedata

_STRONG = re.compile(
    r"\b(?:kodu|kodom|code|skript\w*|funkcij\w*|python\w*|javascript|bug\w*|debug\w*|gresk\w*|"
    r"poprav\w*|ispravi\w*|refaktor\w*|refactor\w*|implement\w*|fix\w*|napisi\w*|napisati|pisanje|"
    r"sastavi\w*|prepravi\w*|sroci\w*|write|rewrite|draft|esej\w*)\b"
    r"|\b(?:moj|ovaj|taj|neki) kod\b|\bkoda?(?=\s*(?:$|[.,?!:;]))")


def is_strong(text) -> bool:
    flat = unicodedata.normalize("NFKD", str(text or "").lower().replace("đ", "dj"))
    return bool(_STRONG.search("".join(c for c in flat if not unicodedata.combining(c))))

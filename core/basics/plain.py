from __future__ import annotations

import re

RAW = re.compile(
    r"resource_exhausted|deadline_exceeded|deadline expired|permission_denied|\bunavailable\b.*\b50[0-9]\b|"
    r"\b(?:429|500|502|503|504)\b\s*(?:(?-i:[A-Z][A-Z_]{3,})|\{|too many|internal|bad gateway|service|gateway|client error|server error)|"
    r"(?:error|code|status)\W{0,4}(?:code)?\W{0,3}(?:429|500|502|503|504)\b|"
    r"no model answered|cheaper models|every cheap model|no model is configured|no gemini key|rate.?limit|exceeded your current quota|"
    r"generativelanguage|googleapis|api[_ ]key|\{'error'|\{\"error\"|traceback|httpx|connecterror|getaddrinfo|"
    r"winerror|errno|read timed out|request timed out|readtimeout|timeouterror|max retries", re.I)

REASONS = (
    (r"api[_ ]?key|api key|permission_denied|unauthenticated|\b401\b|\b403\b", "pristupni ključ za model nije prihvaćen"),
    (r"429|resource_exhausted|quota|rate.?limit|too many|resting|limit", "besplatna kvota modela je za sada potrošena"),
    (r"getaddrinfo|connecterror|connection|network|no live session|winerror 10|offline|unreachable", "nema veze sa internetom ili servisom"),
    (r"504|deadline|timed? ?out|timeout", "model nije odgovorio na vreme"),
    (r"500|502|503|unavailable|overload", "servis modela je trenutno preopterećen"),
    (r"no model is configured|no gemini key|no model", "nijedan model trenutno nije dostupan"),
    (r"out of steps", "zadatak je imao previše koraka"),
    (r"permission|access is denied|winerror 5\b", "Windows nije dozvolio pristup"),
    (r"not found|no such file|winerror 2\b", "ono što je traženo nije pronađeno"),
)
DEFAULT = "nešto nije uspelo u pozadini"
APOLOGY = re.compile(r"Ne mogu sada, ser, evo zašto: (.+?)\. Pokušajte ponovo")


def reason(error) -> str:
    text = str(error or "").lower()
    return next((words for rule, words in REASONS if re.search(rule, text)), DEFAULT)


def sorry(error="") -> str:
    return f"Ne mogu sada, ser, evo zašto: {reason(error)}. Pokušajte ponovo za nekoliko minuta."


def sorry_reason(text) -> str:
    """The reason inside a sorry() sentence, or "" when the text is a real answer."""
    found = APOLOGY.search(str(text or ""))
    return found.group(1) if found else ""


def is_raw(text) -> bool:
    return bool(RAW.search(str(text or "")))


def clean(text: str) -> str:
    text = str(text or "")
    if not is_raw(text):
        return text
    head = re.split(r"[:—(\[{]", text, maxsplit=1)[0].strip()
    prefix = re.match(r"^(SYS|ERR|NET|DBG):", text)
    tag = f"{prefix.group(1)}: " if prefix else ""
    if prefix:
        rest = text[prefix.end():].strip()
        head = re.split(r"[:—(\[{]", rest, maxsplit=1)[0].strip()
    if not head or is_raw(head) or len(head) > 60:
        return f"{tag}{reason(text)}"
    return f"{tag}{head}: {reason(text)}"


def instruction(text: str) -> str:
    text = str(text or "")
    if not is_raw(text) or len(text) > 1200:
        return text
    return failed(text)


def failed(error) -> str:
    from core import session_rules

    return (f"The task failed. Tell the user exactly this sentence and nothing else, {session_rules.spoken()}: "
            f"„{sorry(error)}“ Call no tools.")


def log_line(text):
    if not isinstance(text, str) or not (re.match(r"^(?:SYS|ERR|NET|DBG):|^\[", text) or " failed" in text[:80]):
        return text
    return clean(text)

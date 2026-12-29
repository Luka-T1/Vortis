"""
core/speech_languages.py - the languages the user can SPEAK to the assistant.

Adapted from MARK 58 (CC BY-NC 4.0, FatihMakes/Mark-LVIII). Names come from
locales/names/language_names.json (Unicode CLDR); a language without a name
there falls back to its code. Added for Gemini Live: gemini_locale() maps a
language to the BCP-47 code the Live speech config accepts ("" when the
model should simply be told in the prompt).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_LOCALES = Path(__file__).resolve().parent.parent / "locales"

# Languages Gemini Live's speech_config.language_code accepts, by short code.
GEMINI_LOCALES = {
    "en": "en-US", "es": "es-ES", "fr": "fr-FR", "de": "de-DE", "hi": "hi-IN",
    "pt": "pt-BR", "ar": "ar-XA", "id": "id-ID", "it": "it-IT", "ja": "ja-JP",
    "tr": "tr-TR", "vi": "vi-VN", "bn": "bn-IN", "gu": "gu-IN", "kn": "kn-IN",
    "ml": "ml-IN", "mr": "mr-IN", "ta": "ta-IN", "te": "te-IN", "nl": "nl-NL",
    "ko": "ko-KR", "zh": "cmn-CN", "pl": "pl-PL", "ru": "ru-RU", "sw": "sw-KE",
    "th": "th-TH", "uk": "uk-UA", "ro": "ro-RO",
    # Serbian Latin as the owner speaks it (existing behaviour of this app).
    "sr": "sr-RS",
}

# Names people say that the CLDR English table does not hold.
_ALIASES = {"srpski": "sr", "serbian latin": "sr", "serbian (latin)": "sr", "српски": "sr",
            "srpski jezik": "sr", "chinese": "zh", "mandarin": "zh", "farsi": "fa"}

_names: dict | None = None


def code(value) -> str:
    """An ISO language code as stored ("da-DK" -> "da"), or "" if it is none."""
    c = str(value or "").strip().lower().replace("_", "-").split("-")[0]
    return c if 2 <= len(c) <= 3 and c.isalpha() else ""


def _table() -> dict:
    global _names
    if _names is None:
        try:
            p = _LOCALES / "names" / "language_names.json"
            data = json.loads(p.read_text(encoding="utf-8"))
            _names = data if isinstance(data, dict) else {}
        except Exception as e:
            print(f"[languages] names not read: {type(e).__name__}")
            _names = {}
    return _names


def name(value, ui: str = "en") -> str:
    """The language's name in `ui` (English by default)."""
    c = code(value)
    if not c:
        return str(value or "")
    table = _table()
    ui = str(ui or "en").lower()
    for tag in (ui, ui.split("-")[0], "en"):
        got = (table.get(tag) or {}).get(c)
        if got:
            return got
    return c


def english_name(value) -> str:
    return name(value, "en")


def from_name(value) -> str:
    """The code of a language given by its name in any interface language
    ("Turkish", "Turkce", "Serbian", "srpski") or by its code; "" if unknown."""
    text = " ".join(str(value or "").split()).casefold()
    if not text:
        return ""
    if text in _ALIASES:
        return _ALIASES[text]
    for names in _table().values():
        if isinstance(names, dict):
            for k, v in names.items():
                if isinstance(v, str) and v.casefold() == text:
                    return code(k)
    if re.fullmatch(r"[a-z]{2,3}(?:[-_][a-z0-9]{2,8})*", text):
        return code(text)
    return ""


def gemini_locale(value) -> str:
    """The Gemini Live speech language code for a language name or code, or ""."""
    c = from_name(value)
    if not c:
        return ""
    return GEMINI_LOCALES.get(c, "")


def options() -> list[tuple[str, str]]:
    """[(English name, code)] of the languages with a Gemini Live locale."""
    return sorted(((english_name(c), c) for c in GEMINI_LOCALES), key=lambda r: r[0].casefold())

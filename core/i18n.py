"""
core/i18n.py - interface sentences for plugins, under the names they use.

    from core.i18n import t
    t("confirm.send_email", to="Ana")      -> "Send an email to Ana"

Adapted from MARK 58 (CC BY-NC 4.0, FatihMakes/Mark-LVIII). The HUD stays in
English; plugins that ask for a sentence by key get it from locales/<tag>.json,
English when the language has none, and the key itself when nobody has it.

current() is the interface language (config `ui_language`), "en" when unset.
english_name(tag) is a language's English name for a prompt.
"""
from __future__ import annotations

import json
import string
from functools import lru_cache
from pathlib import Path

SOURCE = "en"
_LOCALES = Path(__file__).resolve().parent.parent / "locales"

_NAMES = {"en": "English", "sr": "Serbian", "hr": "Croatian", "bs": "Bosnian", "de": "German",
          "es": "Spanish", "fr": "French", "it": "Italian", "nl": "Dutch", "pl": "Polish",
          "pt": "Portuguese", "tr": "Turkish", "ru": "Russian", "ja": "Japanese",
          "ko": "Korean", "zh": "Chinese", "ar": "Arabic", "hi": "Hindi"}


class _Holes(dict):
    """format_map that leaves `{unknown}` as it is instead of raising."""
    def __missing__(self, key):
        return "{" + key + "}"


@lru_cache(maxsize=None)
def _strings(tag: str) -> dict:
    try:
        data = json.loads((_LOCALES / f"{tag}.json").read_text(encoding="utf-8"))
        return {k: v for k, v in data.items() if isinstance(v, str) and not k.startswith("_")}
    except (OSError, ValueError):
        return {}


def source_strings() -> dict[str, str]:
    return _strings(SOURCE)


def current() -> str:
    """The interface language ("en", "de"...); English when none was chosen."""
    try:
        from memory.config_manager import load_api_keys
        tag = str(load_api_keys().get("ui_language") or "").strip()
    except Exception:
        tag = ""
    return tag.split("-")[0].lower() or SOURCE


def english_name(tag: str | None = None) -> str:
    """The language's English name ("de" -> "German"); the tag when unknown."""
    tag = (tag or current()).strip() or SOURCE
    short = tag.replace("_", "-").split("-")[0].lower()
    if short in _NAMES:
        return _NAMES[short]
    try:
        from core import speech_languages
        got = speech_languages.name(short, "en")
        if got:
            return got
    except Exception:
        pass
    return tag


def lookup(key: str, tag: str | None = None) -> str | None:
    tag = (tag or current()).lower()
    return _strings(tag).get(key) or source_strings().get(key)


def t(key: str, /, **values) -> str:
    """The sentence for `key`; English when the language has none; the key
    itself when nobody has it."""
    text = lookup(key) or key
    if values:
        try:
            text = string.Formatter().vformat(text, (), _Holes(values))
        except Exception:
            pass
    return text


def phrase(text: str, tag: str | None = None) -> str:
    """An English phrase in the interface language: stays English."""
    return text

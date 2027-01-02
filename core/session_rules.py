from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Callable

PATH = Path.home() / ".vortis" / "session_rules.json"
IDLE_RESET = 6 * 3600
MAX_RULES = 12
MAX_LEN = 300

_lock = threading.Lock()
_listeners: list[Callable[[], None]] = []

CORRECTION_POLICY = (
    "CORRECTING THE USER: correct only a real factual error. Before you correct, make sure you "
    "heard it right: speech recognition mishears words, so when the sentence is garbled, a term "
    "sounds unusual or a correction would hinge on one word, ask 'Did you say ...?' instead of "
    "correcting. If the user corrects themselves in the same or the next sentence, the mistake "
    "is gone: never correct it again, and never repeat a correction you already made."
)


HEARING_POLICY = (
    "HEARING: speech recognition mishears words. When what you heard is garbled, cut off, in a "
    "language the user does not speak, or does not fit the conversation, do not search, open or "
    "run anything for it: ask one short question about what the user meant. Never put a word you "
    "are unsure of into a search."
)


DEFAULT_LANGUAGE = "English"

# Extra spoken-style rules applied only when the session language is Serbian.
# The Serbian words below are the examples the model is given, not UI text.
SERBIAN_RULES = (
    "Serbian means standard Serbian as spoken in Belgrade: ekavian, never ijekavian, and never "
    "Croatian or Bosnian words. Say mleko, vreme, hleb, reka, dete, lepo, voz, hiljada, tačno, "
    "šta, ko, nedelja, porodica, kafa, računar, sprat, univerzitet, opština, uslov, "
    "never mlijeko, vrijeme, kruh, rijeka, dijete, lijepo, vlak, tisuća, točno, što, tko, tjedan, "
    "obitelj, kava, računalo, kat, sveučilište, općina, uvjet. Prefer 'da' with the present tense "
    "(moram da proverim). Months are januar, februar, mart, never siječanj or veljača. Any written "
    "text is in Serbian Latin script."
)


PRIVACY_POLICY = (
    "PRIVACY: never read aloud, write down, save to memory or pass to another tool an email "
    "address, phone number, password, code, account number or other personal detail you see on "
    "the screen or camera, unless the user asks for that exact item. Blurred areas are private on "
    "purpose: do not try to work out what is under them."
)


def _empty() -> dict:
    return {"rules": [], "language": "", "quiet": False, "touched": 0.0}


def _load() -> dict:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
    except Exception:
        return _empty()
    if not isinstance(data, dict) or time.time() - float(data.get("touched") or 0) > IDLE_RESET:
        return _empty()
    out = _empty()
    out["rules"] = [str(r)[:MAX_LEN] for r in data.get("rules") or [] if str(r).strip()][:MAX_RULES]
    out["language"] = str(data.get("language") or "").strip()[:40]
    out["quiet"] = bool(data.get("quiet"))
    out["touched"] = float(data.get("touched") or 0)
    return out


def _save(data: dict) -> None:
    data["touched"] = time.time()
    PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(PATH)


def _changed() -> None:
    for cb in list(_listeners):
        try:
            cb()
        except Exception as e:
            print(f"[SessionRules] listener failed: {e}")


def on_change(cb: Callable[[], None]) -> None:
    if cb not in _listeners:
        _listeners.append(cb)


def state() -> dict:
    with _lock:
        return _load()


def rules() -> list[str]:
    return state()["rules"]


def default_language() -> str:
    try:
        from memory.config_manager import load_api_keys

        lang = str(load_api_keys().get("language") or "").strip()
    except Exception:
        lang = ""
    return normalize(lang) or DEFAULT_LANGUAGE


def normalize(lang: str | None) -> str:
    """A language given as a code ("sr", "de-DE") or any known name becomes its
    English name ("Serbian", "German"); anything unknown is kept as typed."""
    lang = " ".join(str(lang or "").split())
    if not lang:
        return ""
    try:
        from core import speech_languages as sl
        c = sl.from_name(lang)
        if c:
            got = sl.english_name(c)
            if got and got != c:
                return got
    except Exception:
        pass
    return lang


def language() -> str:
    return state()["language"] or followed_language() or default_language()


def spoken() -> str:
    lang = language()
    if is_serbian(lang):
        return "in Serbian (ekavian)"
    return f"in {lang} (translate the given text into {lang} when it is in another language)"


# ── "answer in the language I use" ───────────────────────────────────────────
# Off until the user asks for it: a language they chose is never overruled by a guess.
AUTO = ("auto", "automatic", "any", "follow", "same", "mine")
# Close enough to be heard as each other, and all of them Serbian to this assistant.
_SERBIAN_CODES = {"hr", "bs", "sh", "cnr"}


def is_auto(lang: str | None) -> bool:
    return str(lang or "").strip().lower() in AUTO


def following() -> bool:
    try:
        from memory.config_manager import load_api_keys

        return load_api_keys().get("follow_language") is True
    except Exception:
        return False


def warm() -> None:
    """Load the language identifier in the background, only when it will be used."""
    if following():
        from core import language as spoken

        threading.Thread(target=spoken.warm, name="language-warm", daemon=True).start()


def set_following(on: bool) -> None:
    from memory.config_manager import update_config

    if on != following():
        update_config(follow_language=bool(on))
    if on:
        set_language("default")
        warm()


def followed_language() -> str:
    """The English name of the language the user has been using, "" when not following."""
    if not following():
        return ""
    from core import language as spoken

    return normalize(spoken.current())


def used(text: str) -> str:
    """The user typed or said `text`. Returns its language's English name when following and sure,
    and tells the listeners when the conversation has moved to another language."""
    if not following() or state()["language"]:
        return ""
    from core import language as spoken

    if not spoken.ready():
        warm()
        return ""
    code = spoken.written(text)
    if not code:
        return ""
    code = "sr" if code in _SERBIAN_CODES else code
    before = language()
    spoken.note(code, text)
    if language() != before:
        _changed()
    return normalize(code)


def named(text: str) -> str:
    """`text` with the language to answer in named beside it, so the first answer is right too."""
    lang = used(text)
    return f"{text}\n\n(Answer in {lang}.)" if lang else text


def is_serbian(lang: str | None = None) -> bool:
    text = (lang if lang is not None else language()).strip().lower()
    if text in ("serbian", "srpski", "sr", "sr-rs", "српски"):
        return True
    try:
        from core import speech_languages as sl
        return sl.from_name(text) == "sr"
    except Exception:
        return False


def speech_code(lang: str | None = None) -> str:
    """The Gemini Live speech language code for the session language, "" for
    English (the model's default) or a language Live has no code for."""
    lang = lang if lang is not None else language()
    if lang.strip().lower() in ("", "english", "en"):
        return ""
    try:
        from core import speech_languages as sl
        return sl.gemini_locale(lang)
    except Exception:
        return "sr-RS" if is_serbian(lang) else ""


def set_default_language(lang: str) -> str:
    """Make `lang` the standing language (config `language`), kept across
    restarts. English / empty / default clears it. Returns the stored name."""
    name = normalize(lang)
    if name.lower() in ("", "default", "english", "en"):
        name = ""
    from memory.config_manager import update_config
    update_config(language=name)
    return name or DEFAULT_LANGUAGE


def quiet() -> bool:
    return state()["quiet"]


def touch() -> None:
    with _lock:
        data = _load()
        if (data["rules"] or data["language"] or data["quiet"]) and time.time() - data["touched"] > 600:
            _save(data)


def add(rule: str, quiet_mode: bool | None = None) -> list[str]:
    rule = " ".join(str(rule or "").split())[:MAX_LEN]
    with _lock:
        data = _load()
        if rule and rule.lower() not in (r.lower() for r in data["rules"]):
            data["rules"].append(rule)
            data["rules"] = data["rules"][-MAX_RULES:]
        if quiet_mode is not None:
            data["quiet"] = bool(quiet_mode)
        _save(data)
        out = list(data["rules"])
    _changed()
    return out


def remove(which: str) -> bool:
    which = str(which or "").strip()
    with _lock:
        data = _load()
        before = len(data["rules"])
        if which.isdigit() and 1 <= int(which) <= before:
            data["rules"].pop(int(which) - 1)
        else:
            low = which.lower()
            data["rules"] = [r for r in data["rules"] if low not in r.lower()] if low else data["rules"]
        hit = len(data["rules"]) != before
        if hit:
            _save(data)
    if hit:
        _changed()
    return hit


def set_quiet(on: bool) -> None:
    with _lock:
        data = _load()
        if data["quiet"] == bool(on):
            return
        data["quiet"] = bool(on)
        _save(data)
    _changed()


def set_language(lang: str) -> None:
    lang = normalize(lang)[:40]
    with _lock:
        data = _load()
        data["language"] = "" if lang.lower() in ("", "default") else lang
        _save(data)
    _changed()


def clear() -> None:
    with _lock:
        _save(_empty())
    _changed()


def block() -> str:
    data = state()
    lines = []
    if data["rules"] or data["quiet"]:
        lines.append("[SESSION RULES]")
        lines.append("The user set these rules for this session. They outrank every other instruction "
                     "below, apply to every turn until the user changes them, and survive reconnects.")
        for i, r in enumerate(data["rules"], 1):
            lines.append(f"{i}. {r}")
        if data["quiet"]:
            lines.append("QUIET: do not start talking on your own. Still answer every question or request "
                         "the user says to you, and keep quiet mode as it is while you do. Do not call any tool the user did not ask for: no "
                         "searches, news monitors, check-ins or summaries of your own.")
        lines.append("When the user changes or drops a rule, call session_rules at once.")
    lines.append(CORRECTION_POLICY)
    lines.append(HEARING_POLICY)
    lines.append(PRIVACY_POLICY)
    return "\n".join(lines) + "\n"


def lang_line() -> str:
    lang = language()
    if not lang or lang.lower() in ("english", "en"):
        return ""
    return (f"LANGUAGE: the user works in {lang} this session. Write everything in {lang}, "
            f"overriding any instruction above to use English. Write formulas as plain readable "
            f"text with Unicode symbols, never LaTeX." + (" " + SERBIAN_RULES if is_serbian(lang) else ""))

from __future__ import annotations

import json
import random
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional

from core import confirm, last_utterance, names, outcome
from core.files import atomic_write

HOME = Path.home() / ".vortis"
RATE_PATH = HOME / "outbox_rate.json"
STYLE_DIR = HOME / "style_samples"
LIMIT = 10
GLOBAL_LIMIT = 20
WINDOW = 3600.0
KEY = "outbox"
STYLE_LIMIT = 1500
STYLE_SUFFIXES = {".txt", ".md"}

ALIASES = {
    "whatsapp": ("whatsapp", "wapp", "wp"),
    "instagram": ("instagram", "insta", "ig"),
    "linkedin": ("linkedin", "linked in"),
    "telegram": ("telegram", "tg"),
    "signal": ("signal",),
    "discord": ("discord",),
    "messenger": ("messenger", "facebook", "fb"),
    "email": ("email", "e-mail", "mail", "mejl", "imejl", "gmail", "outlook"),
}
LABELS = {
    "whatsapp": "WhatsApp", "instagram": "Instagram", "linkedin": "LinkedIn",
    "telegram": "Telegram", "signal": "Signal", "discord": "Discord",
    "messenger": "Messenger", "email": "e-pošta",
}
BULK_WORDS = {"svi", "svima", "sve", "all", "everyone", "everybody", "grupa", "group"}
BULK_SPLIT = re.compile(r"[,;\n]|\s+(?:i|and|и)\s+|\s*&\s*", re.IGNORECASE)
FILLER = {"da", "hajde", "slobodno", "molim", "te", "ga", "je", "poruku", "mejl",
          "email", "sada", "odmah", "ok", "okej", "ser", "sir"}
SEND_WORDS = {"posalji", "salji"}
EDIT_WORDS = ("izmeni", "promeni", "ispravi", "prepravi", "preradi", "edit", "izmenite")
CANCEL_WORDS = ("ne", "nemoj", "otkazi", "odustani", "stop", "prekini", "obrisi")

PACE_STEP = (0.6, 1.8)
PACE_TYPE = (1.2, 3.0)

Sender = Callable[[str, str, str], str]
Report = Callable[[str], None]


@dataclass
class Draft:
    platform: str
    to: str
    text: str
    subject: str = ""
    origin: str = "user"
    created: float = field(default_factory=time.time)


_pending: Optional[Draft] = None
_lock = threading.RLock()
_senders: dict[str, Sender] = {}
_report: Optional[Report] = None


def bind(report: Report | None) -> None:
    global _report
    _report = report


def register(platform: str, sender: Sender) -> None:
    _senders[canon(platform)] = sender


def pause(lo: float, hi: float) -> None:
    time.sleep(random.uniform(lo, hi))


def step_pause() -> None:
    pause(*PACE_STEP)


def type_pause() -> None:
    pause(*PACE_TYPE)


def fold(text: str) -> str:
    text = str(text or "").lower().replace("đ", "dj")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9@. ]+", " ", text).strip()


def canon(platform: str) -> str:
    key = fold(platform)
    for name, words in ALIASES.items():
        if any(w == key or w in key.split() for w in words):
            return name
    for name, words in ALIASES.items():
        if any(w in key for w in words if len(w) > 2):
            return name
    return key


def label(platform: str) -> str:
    return LABELS.get(platform, platform.title())


def is_bulk(to) -> bool:
    if isinstance(to, (list, tuple, set)):
        return len(to) != 1
    text = str(to or "").strip()
    if not text:
        return True
    if any(w in BULK_WORDS for w in fold(text).split()):
        return True
    return len([p for p in BULK_SPLIT.split(text) if p.strip()]) > 1


def _read_rate() -> tuple[dict, bool]:
    try:
        raw = RATE_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, True
    except OSError:
        return {}, False
    try:
        data = json.loads(raw)
    except ValueError:
        return {}, False
    return (data, True) if isinstance(data, dict) else ({}, False)


def _load_rate() -> dict:
    return _read_rate()[0]


def _recent(platform: str, now: float) -> list[float]:
    stamps = _load_rate().get(platform, [])
    if not isinstance(stamps, list):
        return []
    return [t for t in stamps if isinstance(t, (int, float)) and now - t < WINDOW]


def _total_recent(now: float) -> int:
    return sum(len(_recent(name, now)) for name in _load_rate())


def rate_block(platform: str, now: float | None = None) -> str:
    now = time.time() if now is None else now
    data, ok = _read_rate()
    if not ok:
        return ("Ser, datoteka sa brojačem poslatih poruka je oštećena ili nečitljiva, "
                "pa iz opreza ne šaljem ništa dok se ne popravi (outbox_rate.json)")
    if _total_recent(now) >= GLOBAL_LIMIT:
        return f"the global limit of {GLOBAL_LIMIT} messages per hour across all apps is used up"
    if len(_recent(platform, now)) >= LIMIT:
        return f"the limit of {LIMIT} messages per hour on {label(platform)} is used up"
    return ""


def rate_left(platform: str, now: float | None = None) -> int:
    now = time.time() if now is None else now
    if rate_block(platform, now):
        return 0
    return max(0, min(LIMIT - len(_recent(platform, now)), GLOBAL_LIMIT - _total_recent(now)))


def record_send(platform: str, now: float | None = None) -> None:
    now = time.time() if now is None else now
    with _lock:
        data, ok = _read_rate()
        if not ok:
            return
        data[platform] = _recent(platform, now) + [now]
        try:
            RATE_PATH.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(RATE_PATH, json.dumps(data))
        except OSError:
            pass


def style_samples(limit: int = STYLE_LIMIT) -> str:
    try:
        files = sorted(p for p in STYLE_DIR.iterdir()
                       if p.is_file() and p.suffix.lower() in STYLE_SUFFIXES)
    except OSError:
        return ""
    parts: list[str] = []
    used = 0
    for path in files:
        try:
            chunk = path.read_text(encoding="utf-8").strip()
        except (OSError, UnicodeDecodeError):
            continue
        if not chunk:
            continue
        chunk = chunk[: max(0, limit - used)]
        if not chunk:
            break
        parts.append(chunk)
        used += len(chunk)
    return "\n---\n".join(parts)


def style_note() -> str:
    samples = style_samples()
    parts = []
    if samples:
        parts.append("Write the draft in the user's own humanized style, matching these "
                     "samples of how he writes (tone, length, punctuation), never copying "
                     f"them: {samples}")
    try:
        from core import duet_context

        brand = duet_context.brand_note()
    except Exception:
        brand = ""
    if brand:
        parts.append(brand)
    return "\n".join(parts)


def classify(answer: str) -> tuple[str, str]:
    raw = str(answer or "").strip()
    words = fold(raw).split()
    if not words:
        return "unknown", ""
    if words[0] in EDIT_WORDS:
        rest = re.sub(r"^\W*\w+\W*", "", raw, count=1).strip()
        return "edit", rest
    if words[0] in CANCEL_WORDS:
        return "cancel", ""
    core = [w for w in words if w not in FILLER]
    if len(core) == 1 and core[0] in SEND_WORDS:
        return "send", ""
    return "unknown", ""


def pending() -> Optional[Draft]:
    with _lock:
        if _pending is None or confirm.pending_key() != KEY:
            return None
        return _pending


def _to_self(draft: Draft) -> bool:
    from core import send_guard

    return send_guard.to_self(draft.platform, draft.to)


def question(draft: Draft) -> str:
    if _to_self(draft):
        return (f"Ser, poruka je samo za tebe, preko {label(draft.platform)}. "
                "Klikni CONFIRM, ili kaži ne šalji ili izmeni.")
    return (f"Ser, da li da pošaljem poruku za {names.display_name(draft.to)} preko {label(draft.platform)}? "
            f"Kaži pošalji, ne šalji ili izmeni.")


def _card(draft: Draft) -> tuple[str, str]:
    who = "ti (samo tvoj nalog)" if _to_self(draft) else names.display_name(draft.to)
    lines = [f"Primalac: {who}", f"Aplikacija: {label(draft.platform)}"]
    if draft.subject:
        lines.append(f"Naslov: {draft.subject}")
    lines.append(f"Tekst: {draft.text}")
    return "SLANJE PORUKE", "\n".join(lines)


def _note_suffix() -> str:
    note = style_note()
    return "\n" + note if note else ""


def propose(platform: str, to: str, text: str, subject: str = "",
            origin: str = "user", replace: bool = True) -> str:
    global _pending
    platform = canon(platform)
    to = str(to or "").strip()
    text = str(text or "").strip()
    if is_bulk(to):
        return outcome.failed("send_message", "only one recipient per message is "
                              "allowed, bulk sending is refused", to=to)
    if not text:
        return outcome.failed("send_message", "no message text was given", to=to)
    from core import send_guard

    refused = send_guard.recipient_reason(platform, to)
    if refused:
        return outcome.failed("send_message", refused, platform=platform, to=to)
    blocked = rate_block(platform)
    if blocked:
        return outcome.failed("send_message", f"{blocked}, so no draft was prepared",
                              platform=platform, to=to)
    draft = Draft(platform, to, text, str(subject or "").strip(), origin)
    with _lock:
        if not replace and pending() is not None:
            return outcome.failed("send_message", "another draft is already waiting "
                                  "for the user's answer", to=to)
        title, detail = _card(draft)
        shown = confirm.request(KEY, title, detail, lambda d=draft: _deliver(d))
        if not shown.startswith("[CONFIRMATION_PENDING]"):
            if pending() is None:
                _pending = None
            return outcome.failed("send_message", shown, platform=platform, to=to)
        _pending = draft
    return outcome.ask(
        "send_message", question(draft),
        platform=platform, to=to) + _note_suffix()


def answer(text: str) -> str:
    kind, rest = classify(text)
    draft = pending()
    if draft is None:
        return outcome.failed("send_message", "there is no draft waiting for an "
                              "answer, nothing was sent")
    if kind == "send":
        return outcome.ask(
            "send_message", "Nothing was sent: a spoken answer never sends a message. "
            "Only the user's own click on CONFIRM on the screen sends this draft. "
            "Tell him that in one sentence and do not call this again.",
            platform=draft.platform, to=draft.to)
    if kind == "cancel":
        confirm.resolve(False)
        clear()
        return outcome.failed("send_message", "the user declined, nothing was sent",
                              platform=draft.platform, to=draft.to)
    if kind == "edit":
        return outcome.ask(
            "send_message",
            "The user wants a change. Write the revised text"
            + (f" following this request: {rest}" if rest else "")
            + f" and call send_message again with receiver={draft.to!r}, "
            f"platform={draft.platform!r} and the new message_text; the "
            "confirmation card will be shown again. The old draft is NOT sent. "
            f"Current text: {draft.text}",
platform=draft.platform, to=draft.to)
    return outcome.ask(
        "send_message", "The answer was not a clear yes or no. Ask again: say "
        "pošalji, ne šalji or izmeni. Nothing was sent.",
        platform=draft.platform, to=draft.to)


def clear() -> None:
    global _pending
    with _lock:
        _pending = None


def _say(text: str) -> None:
    if _report is not None:
        try:
            _report(text)
        except Exception:
            pass


def _deliver(draft: Draft) -> str:
    from core import send_guard

    clear()
    sender = _senders.get(draft.platform)
    refused = send_guard.recipient_reason(draft.platform, draft.to)
    if refused:
        result = outcome.failed("send_message", refused, platform=draft.platform, to=draft.to)
    elif send_guard.switch_reason() and not _to_self(draft):
        result = outcome.failed("send_message", send_guard.switch_reason(),
                                platform=draft.platform, to=draft.to)
    elif send_guard.blind_platform_reason(draft.platform):
        result = outcome.failed("send_message", send_guard.blind_platform_reason(draft.platform),
                                platform=draft.platform, to=draft.to)
    elif sender is None:
        result = outcome.failed("send_message", f"{label(draft.platform)} is not "
                                "supported for sending", to=draft.to)
    elif rate_block(draft.platform):
        result = outcome.failed("send_message", f"{rate_block(draft.platform)}, "
                                "nothing was sent", platform=draft.platform, to=draft.to)
    else:
        step_pause()
        record_send(draft.platform)
        try:
            result = sender(draft.to, draft.text, draft.subject)
        except Exception as exc:
            result = outcome.failed("send_message", f"it failed: {exc}",
                                    platform=draft.platform, to=draft.to)
        if result.startswith((f"status={outcome.DONE} ", f"status={outcome.UNVERIFIED} ")):
            try:
                from core import notify_cache

                notify_cache.mark_answered(draft.to, app=draft.platform)
            except Exception:
                pass
    if outcome.is_problem(result):
        _say("Tell the user, in one or two short sentences in the language you speak with them, "
             "exactly what this says happened, and if the message was not sent "
             "or not confirmed say that plainly: " + result)
    return result

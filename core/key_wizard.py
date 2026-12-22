"""API keys for the cheap models: which are missing, whether a key works, and storing it.

The window is gui/key_wizard.py. A key only ever goes to the service it belongs to and into the
settings file (encrypted there, core/secretstore). Nothing here returns, prints or logs a key, and
a service's own error text is never passed on: some of them quote part of the key.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

TIMEOUT = 15.0


@dataclass(frozen=True)
class Service:
    rung: str
    title: str
    about: str
    page: str           # where the user makes a key
    check_url: str      # answers only to a valid key


SERVICES = (
    Service("deepseek", "DeepSeek",
            "Jeftin model koji preuzima posao kad Gemini zakaže. Naplaćuje se po potrošnji, "
            "pa nalog mora da ima kredit.",
            "https://platform.deepseek.com/api_keys", "https://api.deepseek.com/models"),
    Service("groq", "Groq",
            "Vrlo brz rezervni model. Ima besplatan nivo sa dnevnim ograničenjem.",
            "https://console.groq.com/keys", "https://api.groq.com/openai/v1/models"),
    Service("openrouter", "OpenRouter",
            "Jedan ključ za mnogo modela. Vortis podrazumevano koristi samo besplatne.",
            "https://openrouter.ai/settings/keys", "https://openrouter.ai/api/v1/key"),
)
BY_RUNG = {s.rung: s for s in SERVICES}
DEEPSEEK_BALANCE = "https://api.deepseek.com/user/balance"

_OWNERS = (
    ("sk-or-", "openrouter", "OpenRouter"),
    ("sk-ant-", "", "Anthropic"),
    ("sk-proj-", "", "OpenAI"),
    ("gsk_", "groq", "Groq"),
    ("AIza", "", "Google"),
    ("sk-", "deepseek", "DeepSeek"),
)
_SECRET = re.compile(r"(?:sk-|gsk_|xai-|AIza|AQ\.|ghp_|gho_|github_pat_|glpat-|xox[abps]-)[A-Za-z0-9_.\-]{16,}")


@dataclass(frozen=True)
class Result:
    ok: bool
    text: str           # for the user; never contains the key


def looks_like_secret(text: str) -> bool:
    """Whether copied text is an API key or token, on its own or as NAME=key."""
    text = str(text or "").strip()
    if len(text) > 400 or "\n" in text:
        return False
    return any(_SECRET.fullmatch(p.strip("\"',;")) for p in re.split(r"[\s=:]+", text))


def problem(rung: str, key: str) -> str:
    """Why `key` cannot be a key of this service, "" when it can. Checked before anything is sent,
    so a key pasted at the wrong step does not reach another company."""
    title = BY_RUNG[rung].title
    if not key:
        return "Prvo nalepi ključ."
    if not key.isascii() or not key.isprintable() or " " in key:
        return "Ključ ne sme da ima razmake ni naša slova. Kopiraj ga ponovo."
    for prefix, owner, name in _OWNERS:
        if key.startswith(prefix):
            if owner != rung:
                return f"Ovo liči na {name} ključ, a ovde ide {title}. Ništa nije poslato."
            break
    else:
        return f"Ovo ne liči na {title} ključ. Ništa nije poslato."
    return "Ključ je prekratak, verovatno nije ceo kopiran." if len(key) < 20 else ""


def stored(rung: str, cfg: dict | None = None) -> str:
    from core import models

    cfg = cfg or models.settings()
    conf = models.deepseek_config(cfg) if rung == "deepseek" else models.extra_config(rung, cfg)
    return conf["api_key"]


def missing() -> list[str]:
    from core import models

    cfg = models.settings()
    return [s.rung for s in SERVICES if not stored(s.rung, cfg)]


def _get(url: str, key: str):
    import httpx

    return httpx.get(url, headers={"Authorization": f"Bearer {key}"}, timeout=TIMEOUT)


def _data(reply) -> object:
    try:
        body = reply.json()
    except ValueError:
        return None
    return body.get("data") if isinstance(body, dict) else None


def _model_note(rung: str, data) -> str:
    """A warning when the model Vortis is set to use is not offered to this key."""
    from core import models

    offered = {str(m.get("id")) for m in data if isinstance(m, dict)} if isinstance(data, list) else set()
    wanted = models.model_of(rung, models.NORMAL, models.settings())
    if offered and wanted not in offered:
        return f" Pažnja: model {wanted} nije u ponudi ovog naloga, pa ga treba promeniti u podešavanjima."
    return ""


def _balance_note(key: str) -> str:
    try:
        reply = _get(DEEPSEEK_BALANCE, key)
        empty = reply.status_code == 200 and reply.json().get("is_available") is False
    except Exception:
        return ""
    return " Pažnja: nalog nema kredita, pa model neće odgovarati dok ga ne dopuniš." if empty else ""


def check(rung: str, key: str) -> Result:
    """Ask the service itself whether the key works. Slow (network): never on the Qt thread."""
    service = BY_RUNG[rung]
    bad = problem(rung, key)
    if bad:
        return Result(False, bad)
    try:
        reply = _get(service.check_url, key)
    except Exception as exc:
        return Result(False, f"{service.title} nije dostupan ({type(exc).__name__}). Proveri internet pa pokušaj ponovo.")
    code = reply.status_code
    if code in (401, 403):
        return Result(False, f"{service.title} odbija ovaj ključ ({code}). Proveri da li je ceo i da nije obrisan.")
    if code != 200:
        return Result(False, f"{service.title} trenutno ne može da proveri ključ ({code}). Pokušaj ponovo malo kasnije.")
    data = _data(reply)
    if rung == "openrouter":
        info = data if isinstance(data, dict) else {}
        if info.get("is_management_key"):
            return Result(False, "Ovo je OpenRouter ključ za upravljanje nalogom, a treba običan API ključ.")
        left = info.get("limit_remaining")
        spent = isinstance(left, (int, float)) and left <= 0
        return Result(True, "Ključ radi." + (" Pažnja: potrošen je limit postavljen na ovom ključu." if spent else ""))
    note = _model_note(rung, data)
    if rung == "deepseek":
        note += _balance_note(key)
    return Result(True, "Ključ radi." + note)


def save(rung: str, key: str) -> None:
    """Store a checked key and let the model be used at once, without a restart."""
    from core import models
    from memory.config_manager import save_model_key

    save_model_key(rung, key, nested=rung in models.EXTRA)
    models.reset_cooling(rung)


def status() -> str:
    """Which services have a key. Names only: this text goes to the assistant."""
    gone = missing()
    have = [s.title for s in SERVICES if s.rung not in gone]
    need = [s.title for s in SERVICES if s.rung in gone]
    return f"Imaju ključ: {', '.join(have) or 'nijedan'}. Nedostaje: {', '.join(need) or 'ništa'}."

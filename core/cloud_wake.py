"""Wake Duet in the cloud right after a request is written, instead of waiting for 7:00 or 21:00.

Uses the API trigger of one scheduled task on claude.ai (platform.claude.com, "Trigger a routine
through the API"). The call only starts a run; the answer still comes back through the duet
folder. The request's text goes along, so the run does not wait for Drive to sync.
Without a trigger set up nothing here runs. Set it up with scripts/duet_wake.py.
"""
from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

from core.files import atomic_write

URL = "https://api.anthropic.com/v1/claude_code/routines/{}/fire"
VERSION = "2023-06-01"
NAMESPACE = "duet_wake"
STATE = Path.home() / ".vortis" / "duet_wake.json"
TIMEOUT = 30.0
MAX_PER_DAY = 10        # every run spends the user's Claude limit
MAX_TEXT = 60_000
_ID = re.compile(r"trig_[A-Za-z0-9_]+")
_lock = threading.Lock()


def settings() -> tuple[str, str]:
    from memory.config_manager import get_plugin_config

    conf = get_plugin_config(NAMESPACE) or {}
    return str(conf.get("routine_id") or "").strip(), str(conf.get("fire_token") or "").strip()


def configured() -> bool:
    routine, token = settings()
    return bool(_ID.fullmatch(routine) and token)


def save(routine: str, token: str) -> None:
    """`routine` may be the id or the whole address copied from claude.ai."""
    from memory.config_manager import save_plugin_config

    found = _ID.search(routine or "")
    if not found:
        raise ValueError("Adresa mora da sadrži oznaku koja počinje sa trig_.")
    token = (token or "").strip()
    if not token.startswith("sk-ant-oat") or not token.isascii() or " " in token:
        raise ValueError("Token mora da počinje sa sk-ant-oat i da nema razmake.")
    save_plugin_config(NAMESPACE, {"routine_id": found[0], "fire_token": token})


def _recent(now: float) -> list[float]:
    try:
        rows = json.loads(STATE.read_text(encoding="utf-8"))
        return [float(t) for t in rows if now - float(t) < 86400]
    except (OSError, ValueError, TypeError):
        return []


def _reserve() -> bool:
    now = time.time()
    with _lock:
        rows = _recent(now)
        if len(rows) >= MAX_PER_DAY:
            return False
        try:
            STATE.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(STATE, json.dumps(rows + [now]))
        except OSError:
            return False
    return True


def fire(item_id: str, title: str, body: str, priority: str = "normal") -> tuple[bool, str]:
    """(started, note for the user). Never retried: a second call would start a second run."""
    routine, token = settings()
    if not _ID.fullmatch(routine) or not token:
        return False, "Buđenje Dueta nije podešeno."
    if not _reserve():
        return False, f"Danas je već bilo {MAX_PER_DAY} buđenja."
    import httpx

    text = f"id: {item_id}\npriority: {priority}\ntitle: {title}\n\n{body}"[:MAX_TEXT]
    try:
        reply = httpx.post(URL.format(routine), json={"text": text}, timeout=TIMEOUT, headers={
            "Authorization": f"Bearer {token}", "anthropic-version": VERSION})
    except httpx.TimeoutException:
        return False, "Nije stigla potvrda da je Duet probuđen."
    except httpx.HTTPError as e:
        return False, f"Duet nije probuđen ({type(e).__name__})."
    if reply.status_code != 200:
        why = {401: "token ne važi", 404: "zadatak ne postoji", 429: "dostignut je limit"}.get(
            reply.status_code, f"greška {reply.status_code}")
        return False, f"Duet nije probuđen: {why}."
    return True, "Duet je počeo da radi."

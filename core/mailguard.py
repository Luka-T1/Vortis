from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlparse

from core.files import atomic_write

PATH = Path.home() / ".vortis" / "mail_sites.json"
DEFAULT = ("mail.google.com",)
KNOWN = ("mail.google.com", "outlook.live.com", "outlook.office.com", "outlook.office365.com",
         "mail.yahoo.com", "mail.proton.me", "mail.yandex.com", "mail.aol.com", "mail.zoho.com",
         "icloud.com")
WRITE = {"click", "type", "fill_form", "smart_click", "smart_type", "press"}
READ = {"get_text", "screenshot", "scroll", "get_url", "back", "forward", "reload"}


def host(url: str) -> str:
    url = str(url or "").strip()
    if url and "://" not in url:
        url = "https://" + url
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def is_mail(url: str) -> bool:
    h = host(url)
    if not h:
        return False
    if any(h == k or h.endswith("." + k) for k in KNOWN):
        return True
    first = h.split(".")[0]
    return first in ("mail", "webmail", "posta", "email") or "webmail" in h


def allowed() -> list:
    try:
        data = json.loads(PATH.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return [str(h).lower() for h in data]
    except Exception:
        pass
    return list(DEFAULT)


def _save(hosts: list) -> None:
    PATH.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(PATH, json.dumps(sorted(set(hosts)), indent=1))


def is_allowed(url: str) -> bool:
    h = host(url)
    return any(h == a or h.endswith("." + a) for a in allowed())


def _ask(title: str, detail: str, ok: str) -> bool:
    from core import approval

    return approval.ask(title, detail, ok)


def check_nav(url: str) -> str | None:
    if not is_mail(url) or is_allowed(url):
        return None
    h = host(url)
    if _ask(f"ALLOW READING {h.upper()}?", "Vortis may open and read this mailbox. Writing still "
            "needs your click each time.", "ALLOW"):
        _save(allowed() + [h])
        return None
    return (f"{h} is not on the user's list of mail sites Vortis may read, and the user did not "
            "allow it on screen. Do not open it. Tell the user in one short sentence.")


def check_action(action: str, url: str, detail: str = "") -> str | None:
    if not is_mail(url):
        return None
    if not is_allowed(url):
        return (f"{host(url)} is not on the user's allowed mail sites. Do not read or change "
                "anything there. Tell the user in one short sentence.")
    if action not in WRITE:
        return None
    if _ask(f"{action.replace('_', ' ').upper()} ON {host(url).upper()}?",
            detail or "Vortis wants to change something in your mailbox.", "APPROVE"):
        return None
    return ("The user did not approve this change in the mailbox on screen, so nothing was "
            "written. Do not try again by another route; voice approval does not count. "
            "Tell the user in one short sentence.")

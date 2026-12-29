"""The user's own WhatsApp chat with himself, the only one Vortis may write to.

The chat is opened by the user's own number, through WhatsApp's own click-to-chat address. No
contact is ever searched for, so no other chat can be picked by mistake. The text waits in the
box and only the user can press Enter: nothing here can press a key. For now even this is locked
(send_guard.LOCKED_NETWORKS).
"""
from __future__ import annotations

import re
import sys
from urllib.parse import quote

from core import outcome, send_guard

NUMBER_KEY = "whatsapp_own_number"
LINK_LIMIT = 1900           # Windows cuts longer addresses
SETUP = "the user's own number is not set; he runs: python -m scripts.connect_own whatsapp"


def digits(text: str) -> str:
    return re.sub(r"\D", "", str(text or "")).removeprefix("00")


def own_number() -> str:
    """The number with its country code, digits only, or "" when it is missing or not usable."""
    try:
        from memory import config_manager

        number = digits(config_manager.load_api_keys().get(NUMBER_KEY))
    except Exception:
        return ""
    return number if 8 <= len(number) <= 15 and not number.startswith("0") else ""


def link(number: str, text: str) -> str:
    return f"whatsapp://send?phone={number}&text={quote(text, safe='')}"


def _open(url: str) -> None:
    if send_guard.locked_reason("whatsapp"):
        raise send_guard.SendBlocked("WhatsApp is locked")
    if send_guard.under_test():
        raise send_guard.SendBlocked("the real WhatsApp is not used while tests run")
    if sys.platform != "win32":
        raise OSError("WhatsApp Desktop is driven on Windows only")
    import os

    os.startfile(url)


def deliver(text: str) -> str:
    locked = send_guard.locked_reason("whatsapp")
    if locked:
        return outcome.failed("send_message", locked, platform="WhatsApp")
    body = str(text or "").strip()
    number = own_number()
    if not number:
        return outcome.failed("send_message", SETUP, platform="WhatsApp")
    if not body:
        return outcome.failed("send_message", "no message text was given", platform="WhatsApp")
    url = link(number, body)
    if len(url) > LINK_LIMIT:
        return outcome.failed("send_message", "the text is too long for this way, nothing was opened",
                              platform="WhatsApp")
    try:
        _open(url)
    except Exception as exc:
        return outcome.failed("send_message", f"WhatsApp could not be opened ({type(exc).__name__}), "
                              "nothing was sent", platform="WhatsApp")
    return outcome.unverified("send_message", "the text is waiting in the user's own chat with himself; "
                              "nothing is sent until he presses Enter there", platform="WhatsApp")

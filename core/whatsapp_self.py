"""The user's own WhatsApp chat with himself, the only one Vortis may write to.

The chat is opened by the user's own number, through WhatsApp's own click-to-chat address. No
contact is ever searched for, so no other chat can be picked by mistake. The text waits in the
box and the user presses Enter. Pressing Enter automatically is against WhatsApp's terms: that
part exists, but needs two switches (send_guard.autosend_reason) and checks the open chat twice.
"""
from __future__ import annotations

import re
import sys
import time
from urllib.parse import quote

from core import outcome, send_guard

NUMBER_KEY = "whatsapp_own_number"
LINK_LIMIT = 1900           # Windows cuts longer addresses
OPEN_WAIT = 4.0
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
    if send_guard.under_test():
        raise send_guard.SendBlocked("the real WhatsApp is not used while tests run")
    if sys.platform != "win32":
        raise OSError("WhatsApp Desktop is driven on Windows only")
    import os

    os.startfile(url)


def _press_enter() -> None:
    send_guard.require_ui()
    import pyautogui

    pyautogui.press("enter")


def _front_handle() -> int:
    if sys.platform != "win32":
        return 0
    import ctypes

    return int(ctypes.windll.user32.GetForegroundWindow() or 0)


def open_self_title() -> str:
    """The title of the chat that has the keyboard right now if it is the user's
    own one, else "". Anything that cannot be read counts as somebody else's."""
    from core import chat_reader

    try:
        front = send_guard.windows_touched()
        if not front or not front[0][0].startswith("whatsapp"):
            return ""
        win = chat_reader._window()
        if win is None or not _front_handle() or int(win.handle) != _front_handle():
            return ""
        title = chat_reader.chat_title(*chat_reader._collect(win))
    except Exception:
        return ""
    return title if send_guard.is_self_title(title) else ""


def deliver(text: str) -> str:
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
    automatic = not send_guard.autosend_reason()
    try:
        _open(url)
    except Exception as exc:
        return outcome.failed("send_message", f"WhatsApp could not be opened ({type(exc).__name__}), "
                              "nothing was sent", platform="WhatsApp")
    if not automatic:
        return outcome.unverified("send_message", "the text is waiting in the user's own chat with himself; "
                                  "nothing is sent until he presses Enter there", platform="WhatsApp")
    time.sleep(OPEN_WAIT)
    first = open_self_title()
    if not first:
        return outcome.failed("send_message", "the open chat could not be confirmed as the user's own, so "
                              "Enter was not pressed and nothing was sent", platform="WhatsApp")
    time.sleep(0.3)
    if open_self_title() != first:
        return outcome.failed("send_message", "the open chat changed, so Enter was not pressed and nothing "
                              "was sent", platform="WhatsApp")
    _press_enter()
    return outcome.unverified("send_message", "Enter was pressed in the user's own chat; the delivery was not "
                              "read back", platform="WhatsApp")

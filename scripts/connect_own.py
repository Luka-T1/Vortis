"""Connects the user's own WhatsApp chat and own Gmail mailbox. Run by the user, on his computer:

    python -m scripts.connect_own whatsapp
    python -m scripts.connect_own gmail <the client file downloaded from Google>

Nothing is sent by this script.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from core import gmail_self, send_guard, whatsapp_self


def whatsapp(ask=input) -> int:
    number = whatsapp_self.digits(ask("Tvoj WhatsApp broj sa pozivnim za zemlju (npr. 381641234567): "))
    if not 8 <= len(number) <= 15 or number.startswith("0"):
        print("Broj mora da počinje pozivnim za zemlju, bez nule. Ništa nije sačuvano.")
        return 1
    if whatsapp_self.digits(ask("Još jednom isti broj: ")) != number:
        print("Brojevi se ne slažu. Ništa nije sačuvano.")
        return 1
    from memory import config_manager

    config_manager.update_config(**{whatsapp_self.NUMBER_KEY: number})
    print("Sačuvano. Vortis u WhatsApp-u otvara samo taj chat.")
    return 0


def gmail(path: str) -> int:
    try:
        app = json.loads(Path(path).read_text(encoding="utf-8"))["installed"]
        client_id, client_secret = app["client_id"], app["client_secret"]
    except (OSError, ValueError, KeyError, TypeError):
        print("To nije fajl klijenta tipa Desktop app sa Google-a. Ništa nije sačuvano.")
        return 1
    print("Otvaram Google-ovu stranu za prijavu.")
    try:
        address = gmail_self.sign_in(client_id, client_secret)
    except gmail_self.GmailError as exc:
        print(f"Nije uspelo: {exc}.")
        return 1
    print(f"Povezano: {address}. Vortis može samo da doda mejl u to sanduče, ne može da šalje ni da čita.\n"
          f"Sada obriši preuzeti fajl: {path}")
    return 0


def main(argv: list[str]) -> int:
    if argv and send_guard.locked_reason({"gmail": "email"}.get(argv[0], argv[0])):
        print("Ova mreža je još zaključana u kodu, ništa nije povezano ni sačuvano.")
        return 1
    if argv == ["whatsapp"]:
        return whatsapp()
    if len(argv) == 2 and argv[0] == "gmail":
        return gmail(argv[1])
    print(__doc__)
    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

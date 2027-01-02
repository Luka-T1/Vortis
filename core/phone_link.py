from __future__ import annotations

import json
import secrets
import threading
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable

from core.files import atomic_write

HOME = Path.home() / ".vortis"
CONFIG = HOME / "telegram.env"
API = "https://api.telegram.org/bot{token}/{method}"
PAIR_SECONDS = 600
PAIR_TRIES = 5
HELP = ("Send any task in plain words and I will do it on the PC and answer here. "
        "/status shows what the PC is doing, /list the shopping list, /today water and calories. "
        "Anything risky still waits for confirmation on the PC screen.")


def read_config(path: Path = CONFIG) -> dict:
    out = {}
    try:
        for line in path.read_text(encoding="utf-8").splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                out[k.strip()] = v.strip().strip('"')
    except OSError:
        pass
    return out


def write_config(cfg: dict, path: Path = CONFIG) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, "".join(f"{k}={v}\n" for k, v in cfg.items()))


def chat_ids(cfg: dict) -> set[int]:
    out = set()
    for part in str(cfg.get("TELEGRAM_CHAT_IDS", "")).replace(";", ",").split(","):
        part = part.strip()
        if part.lstrip("-").isdigit():
            out.add(int(part))
    return out


def chunks(text: str, size: int = 3900) -> list[str]:
    text = text.strip() or "(empty)"
    out = []
    while text:
        if len(text) <= size:
            out.append(text)
            break
        cut = text.rfind("\n", 0, size)
        cut = cut if cut > size // 2 else size
        out.append(text[:cut])
        text = text[cut:].lstrip()
    return out


class PhoneLink:
    def __init__(self, handle: Callable[[str], str], log: Callable[[str], None] = print, path: Path = CONFIG):
        self.handle, self.log, self.path = handle, log, path
        self.cfg = read_config(path)
        self.pair_code = ""
        self.pair_until = 0.0
        self.pair_misses = 0
        self._offset = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def token(self) -> str:
        return self.cfg.get("TELEGRAM_BOT_TOKEN", "")

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def call(self, method: str, params: dict | None = None, timeout: float = 20):
        data = urllib.parse.urlencode(params or {}).encode()
        req = urllib.request.Request(API.format(token=self.token, method=method), data=data)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            body = json.loads(r.read().decode("utf-8"))
        if not body.get("ok"):
            raise RuntimeError(body.get("description") or "Telegram refused")
        return body.get("result")

    def send(self, text: str, chat: int | None = None) -> int:
        targets = [chat] if chat else sorted(chat_ids(self.cfg))
        for cid in targets:
            for part in chunks(text):
                self.call("sendMessage", {"chat_id": cid, "text": part})
        return len(targets)

    def start(self) -> str:
        if not self.token:
            return "no bot token"
        if self.running:
            return "already running"
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="phone-link")
        self._thread.start()
        return "started"

    def stop(self) -> None:
        self._stop.set()

    def new_pair_code(self) -> str:
        self.pair_code = f"{secrets.randbelow(900000) + 100000}"
        self.pair_until = time.monotonic() + PAIR_SECONDS
        self.pair_misses = 0
        return self.pair_code

    def _pairing(self, chat: int, text: str) -> str | None:
        if not self.pair_code or chat in chat_ids(self.cfg):
            return None
        if time.monotonic() > self.pair_until:
            self.pair_code = ""
            return None
        guess = text.replace("/pair", "").strip()
        if not guess.isdigit() or len(guess) != 6:
            return None
        if secrets.compare_digest(guess, self.pair_code):
            self._accept(chat)
            self.log(f"SYS: phone paired ({chat})")
            return "Paired. " + HELP
        self.pair_misses += 1
        if self.pair_misses >= PAIR_TRIES:
            self.pair_code = ""
            self.log("SYS: phone pairing stopped after too many wrong codes")
        return None

    def _accept(self, chat: int) -> None:
        ids = chat_ids(self.cfg) | {chat}
        self.cfg["TELEGRAM_CHAT_IDS"] = ",".join(str(i) for i in sorted(ids))
        write_config(self.cfg, self.path)
        self.pair_code = ""

    def on_message(self, chat: int, text: str) -> str | None:
        text = (text or "").strip()
        paired = self._pairing(chat, text)
        if paired:
            return paired
        if chat not in chat_ids(self.cfg):
            return None
        if not text:
            return None
        if text in ("/start", "/help"):
            return HELP
        return self.handle(text)

    def _loop(self) -> None:
        self.log("SYS: phone link listening")
        failures = 0
        while not self._stop.is_set():
            try:
                updates = self.call("getUpdates", {"timeout": 45, "offset": self._offset}, timeout=60)
                failures = 0
            except Exception as e:
                failures += 1
                if failures in (1, 10):
                    self.log(f"SYS: phone link: {e}")
                self._stop.wait(min(60, 3 * failures))
                continue
            for u in updates or []:
                self._offset = max(self._offset, int(u.get("update_id", 0)) + 1)
                msg = u.get("message") or {}
                chat = (msg.get("chat") or {}).get("id")
                if chat is None:
                    continue
                threading.Thread(target=self._answer, args=(int(chat), msg.get("text") or ""),
                                 daemon=True).start()
        self.log("SYS: phone link stopped")

    def _answer(self, chat: int, text: str) -> None:
        try:
            reply = self.on_message(chat, text)
        except Exception as e:
            reply = f"That failed on the PC: {e}"
        if reply:
            try:
                self.send(reply, chat)
            except Exception as e:
                self.log(f"SYS: phone link send failed: {e}")


def quick(text: str) -> str | None:
    if text == "/list":
        from core import shopping
        return shopping.spoken_list()
    if text == "/today":
        from core import health
        return health.spoken()
    if text == "/status":
        return f"The PC is on. Time there: {time.strftime('%H:%M, %d %B')}."
    return None

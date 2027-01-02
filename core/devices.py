"""Which devices Vortis can reach right now, and what to do when one is missing."""
from __future__ import annotations

import platform
import socket
import threading
import time


class TvProbe:
    def __init__(self, every: float = 20.0, timeout: float = 1.2):
        self.every, self.timeout = every, timeout
        self.host = ""
        self.online: bool | None = None
        self._t = 0.0
        self._busy = False

    def _check(self, host: str) -> None:
        name, _, port = host.partition(":")
        try:
            with socket.create_connection((name, int(port or 5555)), timeout=self.timeout):
                ok = True
        except (OSError, ValueError):
            ok = False
        if host == self.host:
            self.online = ok
        self._busy = False

    def poll(self, host: str) -> bool | None:
        if host != self.host:
            self.host, self.online, self._t = host, None, 0.0
        if host and not self._busy and time.time() - self._t > self.every:
            self._t, self._busy = time.time(), True
            threading.Thread(target=self._check, args=(host,), daemon=True, name="tv-probe").start()
        return self.online


def rows(*, tv_host: str, tv_online: bool | None, viewers: int, tv_viewing: bool, phone_token: bool,
         phone_running: bool, muted: bool, mic_name: str, gestures_on: bool,
         hands_seen: bool, hands_on: bool = True) -> list:
    out = [[f"PC · {platform.node().upper()[:16]}", "ONLINE", True, ""]]
    if muted:
        out.append(["MICROPHONE", "MUTED", False, "Unmute to give voice commands"])
    else:
        out.append(["MICROPHONE", (mic_name or "DEFAULT").upper()[:18], True, ""])
    if not gestures_on:
        out.append(["CAMERA · HANDS", "OFF", False, "Turn gestures on in settings"])
    elif not hands_on:
        out.append(["CAMERA · HANDS", "ON REQUEST", False, "Say 'gestures on'"])
    else:
        out.append(["CAMERA · HANDS", "TRACKING" if hands_seen else "READY", True, ""])
    if not tv_host:
        out.append(["TV · FOX ANDROID", "NOT SET", False, "Say 'connect the TV'"])
    elif tv_online is None:
        out.append(["TV · FOX ANDROID", "CHECKING", False, ""])
    elif not tv_online:
        out.append(["TV · FOX ANDROID", "OFFLINE", False, "Turn the TV on, same Wi-Fi, ADB on"])
    else:
        out.append(["TV · FOX ANDROID", "SHOWING HUD" if tv_viewing else "CONNECTED", True,
                    "" if tv_viewing else "Say 'put this on the TV'"])
    if viewers:
        out.append(["PHONE", f"{viewers} VIEWING", True, ""])
    elif phone_token and phone_running:
        out.append(["PHONE", "TELEGRAM LINKED", True, ""])
    elif phone_token:
        out.append(["PHONE", "LINK STOPPED", False, "Say 'start the phone link'"])
    else:
        out.append(["PHONE", "NOT PAIRED", False, "Say 'pair my phone'"])
    return out

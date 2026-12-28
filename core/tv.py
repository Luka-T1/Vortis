"""Put the HUD on the Android TV. The TV is a screen only: its camera and
microphone are never used.

Opening a page needs ADB over the network (Settings > Developer options >
Network debugging on the TV) and `tv_adb` = "<tv-ip>[:5555]" in the config;
connect() finds the TV and saves the address.
"""
from __future__ import annotations

import os
import re
import shlex
import shutil
import socket
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_LOCAL = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
_EXTRA_ADB = (
    _LOCAL / "Microsoft" / "WinGet" / "Links" / "adb.exe",
    _LOCAL / "Android" / "Sdk" / "platform-tools" / "adb.exe",
    Path("C:/platform-tools/adb.exe"),
)
PORT = 5555
ARRIVE_S = 15.0             # how long the TV gets to load the page
ANSWER_S = 6.0              # longer than this, the result is spoken when it is known
ON_TV = "The HUD is on the TV."
MIRROR = "Without any setup, Windows+K on the computer mirrors its whole screen to the TV."


class TvError(Exception):
    """A sentence for the user: what is wrong and what to do."""


def _adb() -> str | None:
    found = shutil.which("adb")
    if found:
        return found
    for p in _EXTRA_ADB:
        if p.exists():
            return str(p)
    return None


def _with_port(host: str) -> str:
    host = str(host or "").strip()
    return f"{host}:{PORT}" if host and ":" not in host else host


def target() -> str:
    try:
        from memory.config_manager import load_api_keys

        return _with_port(load_api_keys().get("tv_adb") or "")
    except Exception:
        return ""


def _run(adb: str, *args: str, timeout: float = 8) -> tuple[int, str]:
    p = subprocess.run([adb, *args], capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, creationflags=_FLAGS)
    return p.returncode, (p.stdout + p.stderr).strip()


def status() -> tuple[str, bool]:
    host = target()
    if not host:
        return "NOT SET", False
    return host.split(":")[0], True


def _need_adb() -> str:
    adb = _adb()
    if not adb:
        raise TvError("The program that talks to the TV (adb) is not installed. In a terminal run: "
                      "winget install Google.PlatformTools")
    return adb


def _link(adb: str, host: str) -> None:
    """A working ADB connection to the TV, or a TvError that says what is missing."""
    try:
        _, said = _run(adb, "connect", host)
        code, state = _run(adb, "-s", host, "get-state")
    except (OSError, subprocess.TimeoutExpired):
        code, said, state = 1, "", ""
    if code == 0 and state.splitlines()[-1:] == ["device"]:
        return
    if re.search(r"unauthorized|authenticate", f"{said} {state}", re.I):
        raise TvError("The TV is asking whether it may trust this computer. Choose 'Always allow' and OK "
                      "on the TV, then ask again.")
    raise TvError(f"The TV at {host.split(':')[0]} does not answer. Check that it is on, on the same Wi-Fi, "
                  "and that Network debugging is on in its Developer options.")


def _has_browser(adb: str, host: str, url: str) -> bool:
    """Android TV often ships without a browser: then nothing, or only a stub
    that shows 'no app can do this', takes the link."""
    _, out = _run(adb, "-s", host, "shell",
                  "cmd package resolve-activity --brief -a android.intent.action.VIEW -d " + shlex.quote(url))
    return not re.search(r"No activity found|frameworkpackagestubs", out)


def _arrived(host: str, since: float, wait_s: float) -> bool:
    from core.hud_mirror import mirror

    name = host.split(":")[0]
    try:
        ip = socket.gethostbyname(name)
    except OSError:
        ip = name
    until = time.monotonic() + wait_s
    while time.monotonic() < until:
        if mirror().last_seen(ip) >= since:
            return True
        time.sleep(0.25)
    return False


def _allow_through_firewall() -> None:
    from core.hud_mirror import PORT as HUD_PORT
    from dashboard.server import fix_network_access

    try:
        fix_network_access(HUD_PORT)
    except Exception as e:
        print(f"[TV] firewall: {type(e).__name__}: {e}")


def open_url(url: str, done: str = ON_TV) -> str:
    """Open a page of the HUD mirror on the TV. Returns `done` only after the
    TV has really asked for the page; anything else says what is wrong."""
    host = target()
    if not host:
        return ("The TV is not connected yet. Turn on Network debugging in the TV's Developer options, then say "
                f"'connect the TV'. {MIRROR}")
    try:
        adb = _need_adb()
        _link(adb, host)
        _run(adb, "-s", host, "shell", "input keyevent KEYCODE_WAKEUP")
        if not _has_browser(adb, host, url):
            raise TvError("The TV has no web browser. Install one from its Play Store, for example TV Bro, "
                          "then ask again.")
        since = time.monotonic()
        code, out = _run(adb, "-s", host, "shell",
                         "am start -a android.intent.action.VIEW -d " + shlex.quote(url))
    except TvError as e:
        return f"{e} {MIRROR}"
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"The TV stopped answering ({type(e).__name__}). {MIRROR}"
    if code != 0 or "Error" in out:
        return f"The TV refused the page: {out[:160]}"
    if _arrived(host, since, ARRIVE_S):
        return done
    _allow_through_firewall()
    return ("The TV opened its browser, but the page did not reach it. Windows Firewall is the usual reason: "
            "if Windows asks for permission now, choose Yes, then ask again.")


def show_hud() -> str:
    from core.hud_mirror import mirror

    return open_url(mirror().url())


def show_code() -> tuple[bool, str]:
    """(the TV opened the code page, what to say)."""
    from core.hud_mirror import mirror

    done = "The code page is on the TV."
    said = open_url(mirror().code_url(), done)
    return said == done, said


def leave() -> str:
    """Back to the TV's own home screen."""
    host = target()
    if not host:
        return "The TV is not connected."
    try:
        adb = _need_adb()
        _link(adb, host)
        code, out = _run(adb, "-s", host, "shell", "input keyevent KEYCODE_HOME")
    except TvError as e:
        return str(e)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"The TV stopped answering ({type(e).__name__})."
    return "The TV is back on its home screen." if code == 0 else f"The TV refused: {out[:160]}"


def find(ip: str = "", port: int = PORT) -> list[str]:
    """Devices on the home network with network debugging on."""
    from core.hud_mirror import local_ip

    mine = ip or local_ip()
    if not re.match(r"(192\.168|10|172\.(1[6-9]|2\d|3[01]))\.", mine):
        return []
    net = mine.rpartition(".")[0]

    def probe(n: int) -> str:
        host = f"{net}.{n}"
        if host == mine:
            return ""
        try:
            with socket.create_connection((host, port), timeout=0.6):
                return host
        except OSError:
            return ""

    with ThreadPoolExecutor(64) as pool:
        return [h for h in pool.map(probe, range(1, 255)) if h]


def connect(address: str = "") -> str:
    """Find the TV (or take its address), check it and remember it."""
    from memory.config_manager import update_config

    address = str(address or "").strip()
    if address and not re.fullmatch(r"[\w.-]+(:\d{1,5})?", address):
        return "That is not an address. It looks like 192.168.1.50, in the TV's network settings."
    try:
        adb = _need_adb()
        if not address:
            found = find()
            if not found:
                return ("I found no TV with Network debugging on. On the TV open Settings, Device preferences, "
                        "About, press Build seven times, then turn on Network debugging in Developer options, "
                        "and ask again. If the TV shows its address, tell it to me.")
            if len(found) > 1:
                return "Several devices answer: " + ", ".join(found) + ". Which one is the TV?"
            address = found[0]
        host = _with_port(address)
        _link(adb, host)
        _, model = _run(adb, "-s", host, "shell", "getprop ro.product.model")
    except TvError as e:
        return str(e)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"The TV stopped answering ({type(e).__name__})."
    update_config(tv_adb=address)
    return f"The TV is connected: {model[:40] or address}."


def soon(job, player, what: str) -> str:
    """Run a slow TV job for a tool: its answer when it is quick, otherwise the
    tool returns now and the answer is spoken when it is known."""
    from core.specialists import say

    out: list[str] = []
    late: list[bool] = []
    lock = threading.Lock()

    def work() -> None:
        try:
            said = job()
        except Exception as e:
            said = f"The TV did not work: {type(e).__name__}: {e}"
        print(f"[TV] {what}: {said}")
        with lock:
            out.append(said)
            tell = bool(late)
        if tell:
            say(player, f"Tell the user in one short sentence: {said}")

    t = threading.Thread(target=work, daemon=True, name="tv")
    t.start()
    t.join(ANSWER_S)
    with lock:
        if out:
            return out[0]
        late.append(True)
    return "Working on it. The result follows by itself; do not say it is done yet."

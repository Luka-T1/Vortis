"""Put the HUD on the Android TV. The TV is a screen only: its camera and
microphone are never used.

Opening a page needs ADB over the network (Settings > Developer options >
Network debugging on the TV) and `tv_adb` = "<tv-ip>[:5555]" in the config.
"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_EXTRA_ADB = (
    Path.home() / "AppData" / "Local" / "Android" / "Sdk" / "platform-tools" / "adb.exe",
    Path("C:/platform-tools/adb.exe"),
)


def _adb() -> str | None:
    found = shutil.which("adb")
    if found:
        return found
    for p in _EXTRA_ADB:
        if p.exists():
            return str(p)
    return None


def target() -> str:
    try:
        from memory.config_manager import load_api_keys

        host = str(load_api_keys().get("tv_adb") or "").strip()
    except Exception:
        host = ""
    if host and ":" not in host:
        host += ":5555"
    return host


def _run(adb: str, *args: str, timeout: float = 8) -> tuple[int, str]:
    p = subprocess.run([adb, *args], capture_output=True, text=True, timeout=timeout,
                       creationflags=_FLAGS)
    return p.returncode, (p.stdout + p.stderr).strip()


def status() -> tuple[str, bool]:
    host = target()
    if not host:
        return "NIJE PODEŠEN", False
    return host.split(":")[0], True


def open_url(url: str) -> str:
    host = target()
    if not host:
        return ("TV nije podešen. Uključi mrežno debagovanje na TV-u i upiši njegovu adresu "
                f"kao tv_adb u podešavanja. Do tada otvori na TV-u: {url}")
    adb = _adb()
    if not adb:
        return f"Nema ADB alata na računaru (Android platform-tools). Otvori na TV-u: {url}"
    try:
        _run(adb, "connect", host)
        code, out = _run(adb, "-s", host, "shell", "am", "start", "-a",
                         "android.intent.action.VIEW", "-d", url)
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"TV se ne javlja ({e}). Otvori na TV-u: {url}"
    if code != 0 or "Error" in out:
        return f"TV je odbio stranicu: {out[:160]}"
    return "HUD je na TV-u."


def show_hud() -> str:
    from core.hud_mirror import mirror

    return open_url(mirror().url())

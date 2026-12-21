"""Keep the wake-phrase listener (vortis_listener.pyw) alive.

The listener is started once at Windows sign-in from the Run key. If it ever stops, nothing brought
it back until the next sign-in, so saying "Hey Jarvis" with Vortis closed did nothing. Vortis now
starts it again on its own start, but only when the Run key still has it, so turning the listener
off in Windows settings is respected. The listener's own port lock prevents a second copy.
"""
from __future__ import annotations

import socket
import subprocess
import sys
from pathlib import Path

LOCK_PORT = 47654
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
VALUE = "VortisListener"


def enabled() -> bool:
    if sys.platform != "win32":
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return bool(winreg.QueryValueEx(key, VALUE)[0])
    except OSError:
        return False


def running(port: int = LOCK_PORT) -> bool:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    try:
        probe.bind(("127.0.0.1", port))
    except OSError:
        return True
    finally:
        probe.close()
    return False


def ensure(root: Path, is_enabled=enabled, is_running=running, spawn=None) -> str:
    script = Path(root) / "vortis_listener.pyw"
    if not script.exists() or not is_enabled():
        return "off"
    if is_running():
        return "running"
    exe = Path(sys.executable)
    windowless = exe.with_name("pythonw.exe")
    cmd = [str(windowless if windowless.exists() else exe), str(script)]
    (spawn or _spawn)(cmd, Path(root))
    return "started"


def _spawn(cmd: list[str], cwd: Path) -> None:
    flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(cmd, cwd=str(cwd), creationflags=flags, close_fds=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

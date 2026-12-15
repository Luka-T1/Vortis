"""One running copy per user: later launches hand their request to it."""
from __future__ import annotations

import socket
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable

HOST = "127.0.0.1"
PORT = 47653
COMMANDS = ("show", "toggle", "wake", "background", "quit", "testiraj-osnovno")


def signal_running(command: str = "show", timeout: float = 0.6) -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=timeout) as s:
            s.sendall(f"vortis:{command}\n".encode())
            return s.recv(8).startswith(b"ok")
    except OSError:
        return False


def is_running(timeout: float = 0.3) -> bool:
    try:
        with socket.create_connection((HOST, PORT), timeout=timeout):
            return True
    except OSError:
        return False


def wait_until_free(timeout: float = 30.0, step: float = 0.25) -> bool:
    end = time.monotonic() + timeout
    while is_running():
        if time.monotonic() >= end:
            return False
        time.sleep(step)
    return True


def relaunch(root: Path, executable: str | None = None) -> subprocess.Popen:
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen([executable or sys.executable, str(Path(root) / "vortis.pyw"), "restart"],
                            cwd=str(root), creationflags=flags, close_fds=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


class InstanceServer:
    def __init__(self, handler: Callable[[str], None]):
        self.handler = handler
        self._sock: socket.socket | None = None

    def start(self) -> bool:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            s.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            s.bind((HOST, PORT))
        except OSError:
            s.close()
            return False
        s.listen(4)
        self._sock = s
        threading.Thread(target=self._loop, daemon=True, name="instance").start()
        return True

    def _loop(self) -> None:
        while self._sock is not None:
            try:
                conn, _ = self._sock.accept()
            except OSError:
                return
            with conn:
                conn.settimeout(1.0)
                try:
                    line = conn.recv(64).decode(errors="ignore").strip()
                except OSError:
                    continue
                cmd = line.removeprefix("vortis:")
                if cmd not in COMMANDS:
                    continue
                try:
                    conn.sendall(b"ok\n")
                except OSError:
                    pass
                try:
                    self.handler(cmd)
                except Exception as e:
                    print(f"[Instance] {cmd}: {e}")

    def close(self) -> None:
        s, self._sock = self._sock, None
        if s is not None:
            s.close()

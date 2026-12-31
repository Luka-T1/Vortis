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
COMMANDS = ("show", "toggle", "wake", "sleep", "background", "quit", "testiraj-osnovno")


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


def owner_pid(port: int | None = None) -> int | None:
    port = PORT if port is None else port
    try:
        import psutil

        for c in psutil.net_connections(kind="tcp"):
            if c.status == psutil.CONN_LISTEN and c.laddr and c.laddr.port == port and c.pid:
                return c.pid
    except Exception:
        return None
    return None


def _runs_vortis(pid: int) -> bool:
    try:
        import psutil

        cmd = " ".join(psutil.Process(pid).cmdline()).lower()
    except Exception:
        return False
    return "vortis.pyw" in cmd


def replace_running(grace: float = 12.0, final: float = 8.0) -> str:
    if not is_running():
        return "free"
    pid = owner_pid()
    if pid is not None and not _runs_vortis(pid):
        pid = None
    signal_running("quit", timeout=1.5)
    if wait_until_free(grace) and _wait_gone(pid, grace):
        return "quit"
    if pid is None or not _runs_vortis(pid):
        return "stuck"
    if is_running() and owner_pid() != pid:
        return "stuck"
    _end_process(pid)
    if wait_until_free(final) and _wait_gone(pid, final):
        return "killed"
    return "stuck"


def _pid_alive(pid: int | None) -> bool:
    if pid is None:
        return False
    try:
        import psutil

        return psutil.pid_exists(pid) and psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except Exception:
        return False


def _wait_gone(pid: int | None, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while _pid_alive(pid):
        if time.monotonic() >= end:
            return False
        time.sleep(0.1)
    return True


def _end_process(pid: int) -> None:
    try:
        import psutil

        psutil.Process(pid).kill()
    except Exception:
        pass


def relaunch(root: Path, executable: str | None = None) -> subprocess.Popen:
    flags = 0
    if sys.platform == "win32":
        flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    return subprocess.Popen([executable or sys.executable, str(Path(root) / "vortis.pyw"), "restart"],
                            cwd=str(root), creationflags=flags, close_fds=True,
                            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                            stderr=subprocess.DEVNULL)


class InstanceServer:
    def __init__(self, handler: Callable[[str], None] | None = None):
        self.handler = handler
        self._sock: socket.socket | None = None
        self._waiting: list[str] = []
        self._lock = threading.Lock()

    def attach(self, handler: Callable[[str], None]) -> list[str]:
        with self._lock:
            self.handler = handler
            waiting, self._waiting = self._waiting, []
        return list(dict.fromkeys(waiting))

    def _deliver(self, cmd: str) -> None:
        with self._lock:
            handler = self.handler
            if handler is None:
                self._waiting.append(cmd)
                return
        handler(cmd)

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
                    self._deliver(cmd)
                except Exception as e:
                    print(f"[Instance] {cmd}: {e}")

    def close(self) -> None:
        s, self._sock = self._sock, None
        if s is not None:
            s.close()


_claimed: InstanceServer | None = None


def claim(command: str = "show", answer: float = 5.0) -> bool:
    global _claimed
    for _ in range(3):
        server = InstanceServer()
        if server.start():
            _claimed = server
            return True
        if signal_running(command, timeout=answer):
            return False
        pid = owner_pid()
        if pid is not None:
            return not _runs_vortis(pid)
    return True


def adopt(handler: Callable[[str], None]) -> tuple[InstanceServer | None, list[str]]:
    global _claimed
    server, _claimed = _claimed, None
    if server is not None:
        return server, server.attach(handler)
    server = InstanceServer(handler)
    return (server, []) if server.start() else (None, [])

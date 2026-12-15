import threading
import time

import pytest

from core import instance


@pytest.fixture
def free_port(monkeypatch):
    import socket

    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    monkeypatch.setattr(instance, "PORT", port)
    return port


def test_not_running_when_nobody_listens(free_port):
    assert not instance.is_running()
    assert instance.wait_until_free(1.0)


def test_wait_until_free_returns_once_the_old_copy_exits(free_port):
    server = instance.InstanceServer(lambda cmd: None)
    assert server.start()
    assert instance.is_running()
    threading.Timer(0.6, server.close).start()
    start = time.monotonic()
    assert instance.wait_until_free(5.0, step=0.1)
    assert time.monotonic() - start >= 0.5


def test_wait_until_free_gives_up(free_port):
    server = instance.InstanceServer(lambda cmd: None)
    assert server.start()
    try:
        assert not instance.wait_until_free(0.4, step=0.1)
    finally:
        server.close()


def test_probe_is_not_a_command(free_port):
    seen = []
    server = instance.InstanceServer(seen.append)
    assert server.start()
    try:
        instance.is_running()
        time.sleep(0.2)
        assert seen == []
    finally:
        server.close()


def test_relaunch_starts_vortis_with_restart(monkeypatch, tmp_path):
    calls = {}

    class Fake:
        def __init__(self, args, **kw):
            calls["args"] = args
            calls["cwd"] = kw.get("cwd")

    monkeypatch.setattr(instance.subprocess, "Popen", Fake)
    instance.relaunch(tmp_path, executable="py")
    assert calls["args"] == ["py", str(tmp_path / "vortis.pyw"), "restart"]
    assert calls["cwd"] == str(tmp_path)


_SERVER = """
import socket, sys, time
port, mode = int(sys.argv[1]), sys.argv[2]
s = socket.socket()
s.bind(("127.0.0.1", port))
s.listen(4)
print("ready", flush=True)
while True:
    c, _ = s.accept()
    data = c.recv(64)
    c.sendall(b"ok\\n")
    c.close()
    if mode == "obey" and b"quit" in data:
        break
    if mode == "obey_slow" and b"quit" in data:
        s.close()
        time.sleep(60)
"""


def _start(tmp_path, port, mode, name):
    import subprocess
    import sys

    script = tmp_path / name
    script.write_text(_SERVER, encoding="utf-8")
    p = subprocess.Popen([sys.executable, str(script), str(port), mode],
                         stdout=subprocess.PIPE, text=True)
    p.stdout.readline()
    return p


def test_replace_running_free(free_port):
    assert instance.replace_running(1.0, 1.0) == "free"


def test_replace_running_lets_the_old_copy_quit(free_port, tmp_path):
    p = _start(tmp_path, free_port, "obey", "vortis.pyw")
    try:
        assert instance.replace_running(5.0, 2.0) == "quit"
        assert p.poll() is not None
        assert not instance.is_running()
    finally:
        p.kill()


def test_replace_running_ends_a_copy_that_ignores_quit(free_port, tmp_path):
    p = _start(tmp_path, free_port, "ignore", "vortis.pyw")
    try:
        assert instance.replace_running(1.0, 5.0) == "killed"
        assert p.wait(timeout=5) is not None
    finally:
        p.kill()


def test_replace_running_ends_a_copy_that_frees_the_port_but_stays_alive(free_port, tmp_path):
    p = _start(tmp_path, free_port, "obey_slow", "vortis.pyw")
    try:
        assert instance.replace_running(1.0, 5.0) == "killed"
        assert p.wait(timeout=5) is not None
    finally:
        p.kill()


def test_replace_running_never_ends_a_foreign_process(free_port, tmp_path):
    p = _start(tmp_path, free_port, "ignore", "other.py")
    try:
        assert instance.replace_running(0.5, 0.5) == "stuck"
        assert p.poll() is None
    finally:
        p.kill()

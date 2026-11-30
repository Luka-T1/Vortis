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

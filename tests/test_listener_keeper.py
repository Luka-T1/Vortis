import socket

from core import listener_keeper as lk


def _root(tmp_path):
    (tmp_path / "vortis_listener.pyw").write_text("", encoding="utf-8")
    return tmp_path


def test_starts_the_listener_when_it_is_enabled_but_not_running(tmp_path):
    started = []
    state = lk.ensure(_root(tmp_path), is_enabled=lambda: True, is_running=lambda: False,
                      spawn=lambda cmd, cwd: started.append(cmd[-1]))
    assert state == "started" and started[0].endswith("vortis_listener.pyw")


def test_leaves_it_alone_when_running_or_turned_off(tmp_path):
    root, started = _root(tmp_path), []
    spawn = lambda cmd, cwd: started.append(cmd)
    assert lk.ensure(root, is_enabled=lambda: True, is_running=lambda: True, spawn=spawn) == "running"
    assert lk.ensure(root, is_enabled=lambda: False, is_running=lambda: False, spawn=spawn) == "off"
    assert started == []


def test_running_sees_the_port_lock():
    holder = socket.socket()
    holder.bind(("127.0.0.1", 0))
    port = holder.getsockname()[1]
    try:
        assert lk.running(port)
    finally:
        holder.close()

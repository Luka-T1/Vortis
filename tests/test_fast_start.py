import json
import socket
import subprocess
import sys
import textwrap
import threading
import time
from pathlib import Path

import pytest

from core import hud_mirror, instance, lazy, models, selftests
from core.tasks import store

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def port(monkeypatch):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        number = s.getsockname()[1]
    monkeypatch.setattr(instance, "PORT", number)
    monkeypatch.setattr(instance, "_claimed", None)
    yield number
    if instance._claimed is not None:
        instance._claimed.close()


def test_second_copy_hands_its_command_to_the_first(port):
    assert instance.claim("show")
    first = instance._claimed
    assert not instance.claim("wake")
    assert not instance.claim("wake")
    time.sleep(0.2)
    seen = []
    server, waiting = instance.adopt(seen.append)
    assert server is first
    assert waiting == ["wake"]
    try:
        assert instance.signal_running("show")
        time.sleep(0.2)
        assert seen == ["show"]
    finally:
        server.close()


def test_two_copies_started_together_leave_one(port):
    code = f"""
        import sys, time
        from core import instance
        instance.PORT = {port}
        instance._runs_vortis = lambda pid: True
        print(instance.claim("show"), flush=True)
        sys.stdin.read()
    """
    copies = [subprocess.Popen([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, text=True,
                               stdin=subprocess.PIPE, stdout=subprocess.PIPE) for _ in range(3)]
    try:
        said = [p.stdout.readline().strip() for p in copies]
    finally:
        for p in copies:
            p.communicate(timeout=30)
    assert sorted(said) == ["False", "False", "True"]


def test_a_stranger_on_the_port_does_not_stop_the_start(port, monkeypatch):
    monkeypatch.setattr(instance, "_runs_vortis", lambda pid: False)
    with socket.socket() as s:
        s.bind(("127.0.0.1", port))
        s.listen()
        assert instance.claim("show", answer=0.2)


@pytest.mark.parametrize("sent, handled", [(["toggle", "show"], ["front"]), (["wake"], ["wake"]), (["quit"], ["quit"])])
def test_commands_sent_during_the_start_run_once(sent, handled):
    code = f"""
        import core.instance as instance
        from PyQt6.QtCore import QTimer
        from PyQt6.QtWidgets import QApplication, QMainWindow
        from gui.presence import Presence
        instance.adopt = lambda emit: (None, {sent!r})
        seen = []
        Presence._handle = lambda self, cmd: seen.append(cmd)
        app = QApplication([])
        win = QMainWindow()
        keep = Presence(win)
        QTimer.singleShot(200, app.quit)
        app.exec()
        assert seen == {handled!r}, seen
    """
    done = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, timeout=60,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stdout + done.stderr


def test_listing_the_models_never_asks_ollama(monkeypatch):
    def asked(*a, **k):
        raise AssertionError("network on the calling thread")

    monkeypatch.setattr(models, "ollama_installed", asked)
    monkeypatch.setattr(models, "_http", asked)
    assert models.rows()


def test_files_saved_by_many_threads_stay_whole(tmp_path):
    path = tmp_path / "state.json"
    failed = []

    def save(n):
        try:
            for i in range(10):
                store.write_json(path, {"n": n, "i": i, "pad": "x" * 2000})
        except FileNotFoundError as e:
            failed.append(e)
        except PermissionError:
            pass

    threads = [threading.Thread(target=save, args=(n,)) for n in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not failed
    assert len(json.loads(path.read_text(encoding="utf-8"))["pad"]) == 2000
    assert not list(tmp_path.glob("*.tmp"))


def test_mirror_starts_without_a_name_lookup(monkeypatch):
    def asked(*a):
        raise AssertionError("reverse lookup")

    monkeypatch.setattr(socket, "getfqdn", asked)
    server = hud_mirror._Server(("127.0.0.1", 0), hud_mirror.BaseHTTPRequestHandler)
    try:
        assert server.server_port == server.server_address[1]
    finally:
        server.server_close()


def test_start_does_not_load_the_heavy_modules():
    code = """
        import sys
        import main
        assert "google.genai" not in sys.modules
        assert main.types.Blob.__name__ == "Blob"
        assert "google.genai" in sys.modules
    """
    done = subprocess.run([sys.executable, "-c", textwrap.dedent(code)], cwd=ROOT, timeout=120,
                          capture_output=True, text=True)
    assert done.returncode == 0, done.stderr


def test_lazy_module_reports_what_is_missing():
    assert lazy.available("json")
    assert not lazy.available("no_such_module_here")
    assert lazy.LazyModule("json").dumps([1]) == "[1]"


def test_stopping_ends_a_running_self_test(monkeypatch):
    monkeypatch.setattr(selftests, "_children", set())
    monkeypatch.setattr(selftests, "_stopping", threading.Event())
    out = []
    t = threading.Thread(target=lambda: out.append(
        selftests._run_child([sys.executable, "-c", "import time; time.sleep(60)"], timeout=90)))
    t.start()
    end = time.monotonic() + 10
    while not selftests._children and time.monotonic() < end:
        time.sleep(0.05)
    selftests.stop()
    t.join(15)
    assert out and out[0].returncode != 0

import inspect
import sys
import threading
import time
from types import ModuleType, SimpleNamespace

import pytest

pytest.importorskip("PyQt6.QtWidgets")

from PyQt6.QtWidgets import QApplication, QLabel, QMainWindow, QWidget  # noqa: E402


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def pump(app, ready, limit=3.0):
    end = time.monotonic() + limit
    while not ready() and time.monotonic() < end:
        app.processEvents()
        time.sleep(0.01)
    return ready()


@pytest.fixture
def panel(app, tmp_path, monkeypatch):
    from gui import providers_panel
    from memory import config_manager
    from providers import registry

    monkeypatch.setattr(config_manager, "CONFIG_FILE", tmp_path / "api_keys.json")
    monkeypatch.setattr(registry, "discover", lambda *a, **k: [])
    ov = providers_panel.ProvidersOverlay()
    ov._status["fake"] = QLabel()
    yield ov
    ov.deleteLater()


def test_voice_download_status_reaches_the_panel(app, panel, monkeypatch):
    threads = []
    module = ModuleType("providers.fake_voice")

    def prepare(values, report):
        threads.append(threading.current_thread())
        report(True, "voice is ready.")

    module.prepare = prepare
    monkeypatch.setitem(sys.modules, "providers.fake_voice", module)
    panel._registry = SimpleNamespace(get_declaration=lambda pid: {"_module": "fake_voice"})
    panel._prepare("fake")
    assert pump(app, lambda: "voice is ready." in panel._status["fake"].text())
    assert threads and threads[0] is not threading.main_thread()


@pytest.mark.parametrize("code, shown", [(0, "installed"), (1, "no matching package")])
def test_install_result_reaches_the_panel(app, panel, monkeypatch, code, shown):
    import subprocess

    monkeypatch.setattr(subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=code, stdout=b"no matching package"))
    panel._registry = SimpleNamespace(get_declaration=lambda pid: {"install": "some-package"})
    panel._install("fake")
    assert pump(app, lambda: shown in panel._status["fake"].text()), panel._status["fake"].text()


def test_phone_connection_is_shown_from_the_qt_thread(app):
    from gui import window
    from gui.overlays import RemoteKeyOverlay

    class Bare(window.MainWindow):
        def __init__(self):
            QMainWindow.__init__(self)
            if hasattr(self, "_phone_sig"):
                self._phone_sig.connect(self._on_phone_connected)

    win, host, marked = Bare(), QWidget(), []
    overlay = RemoteKeyOverlay("http://127.0.0.1", "123456", parent=host)
    shown = overlay.mark_connected
    overlay.mark_connected = lambda: (marked.append(threading.current_thread()),
                                      threading.current_thread() is threading.main_thread() and shown())
    win._remote_overlay = overlay
    host.show()
    overlay.show()
    worker = threading.Thread(target=win.notify_phone_connected)
    worker.start()
    worker.join(5)
    assert pump(app, lambda: marked)
    assert marked == [threading.main_thread()]
    assert not overlay._ctimer.isActive() and overlay._key_lbl.text() == "CONNECTED"
    assert "self._phone_sig.connect(self._on_phone_connected)" in inspect.getsource(window.MainWindow)
    overlay.deleteLater()
    host.deleteLater()
    win.deleteLater()

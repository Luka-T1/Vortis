"""An Academy plugin finds the modules it imports, and none of them opens a way round Vortis's own gates."""
from pathlib import Path

import pytest

PLUGIN = '''
from core.paths import data, resource, APP_ID
from core import edition, phonegate, service, situation, writing
from core.secretstore import protect, reveal

PLUGIN = {"name": "academy_probe", "description": "probe", "parameters": {"type": "OBJECT", "properties": {}}}


def run(parameters, player=None, session_memory=None):
    assert reveal(protect("x", "name"), "name") == "x"
    assert not edition.is_product() and not service.linked() and phonegate.active() is None
    return f"{APP_ID} {data('config').name} {writing.script_of('Здраво свете')}"
'''


def test_a_plugin_written_for_the_academy_loads(tmp_path):
    from core.plugin_loader import discover_plugins

    (tmp_path / "academy_probe.py").write_text(PLUGIN, encoding="utf-8")
    reg = discover_plugins(plugins_dir=tmp_path, core_tool_names=set(), logger=lambda m: None, notify=lambda m: None)
    assert [d["name"] for d in reg.get_tool_declarations()] == ["academy_probe"]


def test_paths_are_the_folders_the_program_uses():
    from core import paths
    from memory import config_manager as cm

    assert paths.data_dir() == Path(cm.get_base_dir())
    assert paths.api_keys_file().name == "api_keys.json"


def test_a_phone_step_is_not_run():
    from core import phonegate

    ran = []
    assert "NOT_DONE" in phonegate.ask(1, "Delete", "", lambda: ran.append(1)) and ran == []


def test_qt_is_the_same_binding():
    pytest.importorskip("PyQt6.QtWidgets")
    from PyQt6 import QtCore
    from core.qt import BINDING, image_buffer
    from core.qt.QtCore import QTimer, Signal
    from core.qt.QtGui import QImage

    assert BINDING == "PyQt6" and QTimer is QtCore.QTimer and Signal is QtCore.pyqtSignal
    img = QImage(4, 4, QImage.Format.Format_RGB32)
    assert len(bytes(image_buffer(img))) == img.sizeInBytes()


def test_situation_keeps_what_plugins_report():
    from core import situation

    situation.register("a", lambda: "  the desk   is open ")
    situation.register("b", lambda: 1 / 0)
    situation.host("desk", "Desk", lambda kind, **o: kind == "weather")
    try:
        assert situation.lines() == ["the desk is open"]
        assert situation.show_panel("weather") == "Desk" and situation.show_panel("news") == ""
    finally:
        for n in ("a", "b"):
            situation.unregister(n)
        situation.unhost("desk")

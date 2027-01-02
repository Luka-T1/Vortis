import json
import sys
import threading
import time
import types
import urllib.error
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import code_tv, hud_mirror, privacy, projects, sensors, undo
from plugins import code_on_tv


class Model:
    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def generate_content(self, prompt):
        self.prompts.append(prompt)
        return types.SimpleNamespace(text=self.replies.pop(0))


def block(find, new):
    return f"<<<<<<< FIND\n{find}\n=======\n{new}\n>>>>>>> REPLACE\n"


def vscode(*titles):
    return [{"title": t, "exe": "Code.exe", "rect": (0, 0, 800, 600)} for t in titles]


@pytest.fixture
def project(tmp_path, monkeypatch):
    folder = tmp_path / "Demo"
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "main.py").write_bytes(b"def a():\n    return 1\n")
    windows = []
    monkeypatch.setattr(privacy, "_windows", lambda: list(windows))
    monkeypatch.setattr(projects, "roots", lambda: [tmp_path])
    monkeypatch.setattr(projects, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(code_tv, "_last", None)
    undo.clear()
    yield types.SimpleNamespace(folder=folder.resolve(), main=(folder / "src" / "main.py").resolve(),
                                windows=windows)
    undo.clear()


def test_title():
    tab = code_tv.parse_title("● hud.html - Vortis-mark - Visual Studio Code")
    assert (tab.file, tab.project, tab.dirty) == ("hud.html", "Vortis-mark", True)
    assert code_tv.parse_title("Welcome - Demo - Visual Studio Code").file == ""
    assert code_tv.parse_title("main.py - Notepad") is None


def test_resolve_front_tab_then_named_then_new(project):
    project.windows += vscode("main.py - Demo - Visual Studio Code")
    assert code_tv.resolve() == (project.folder, project.main)
    assert code_tv.resolve("main")[1] == project.main
    assert code_tv.resolve("util", language="JavaScript")[1] == project.folder / "util.js"


def test_resolve_never_guesses(project):
    with pytest.raises(code_tv.CodeError, match="Which file"):
        code_tv.resolve()
    project.windows += vscode("ghost.py - Demo - Visual Studio Code")
    with pytest.raises(code_tv.CodeError, match="could not find"):
        code_tv.resolve()
    (project.folder / "main.py").write_text("")
    with pytest.raises(code_tv.CodeError, match="Several"):
        code_tv.resolve("main")
    for bad in (".env", "api_keys.json", "../x.py"):
        with pytest.raises(code_tv.CodeError):
            code_tv.resolve(bad)


def test_write_keeps_line_ends_and_undo_is_exact(project):
    raw = "# š\r\ndef a():\r\n    return 1\r\n".encode()
    project.main.write_bytes(raw)
    m = Model(block("    return 1", "    return 2\n\n\ndef b():\n    return 3"))
    assert code_tv.write(project.folder, project.main, "add b", m) == (3, 7)
    assert project.main.read_bytes() == "# š\r\ndef a():\r\n    return 2\r\n\r\n\r\ndef b():\r\n    return 3\r\n".encode()
    assert list(project.main.parent.iterdir()) == [project.main]
    assert "Undone" in undo.undo_last()
    assert project.main.read_bytes() == raw


def test_undo_leaves_later_work_alone(project):
    code_tv.write(project.folder, project.main, "x", Model(block("    return 1", "    return 2")))
    project.main.write_text("mine")
    assert "Could not undo" in undo.undo_last()
    assert project.main.read_text() == "mine"


def test_new_file_and_undo(project):
    path = project.folder / "new.py"
    code_tv.write(project.folder, path, "x", Model("```python\nx = 1\n```"))
    assert path.read_text() == "x = 1\n"
    undo.undo_last()
    assert not path.exists()


def test_bad_answers_never_reach_the_file(project):
    before = project.main.read_bytes()
    m = Model(block("    return 9", "    pass"), block("    return 1", "    return ("))
    with pytest.raises(code_tv.CodeError, match="untouched"):
        code_tv.write(project.folder, project.main, "x", m)
    assert "occurs 0 times" in m.prompts[1]
    assert project.main.read_bytes() == before and not undo.can_undo()


def test_unsaved_or_changed_file_is_left_alone(project):
    project.windows += vscode("● main.py - Demo - Visual Studio Code")
    with pytest.raises(code_tv.CodeError, match="unsaved"):
        code_tv.write(project.folder, project.main, "x", Model())
    project.windows.clear()

    class Slow(Model):
        def generate_content(self, prompt):
            project.main.write_text("typed meanwhile")
            return super().generate_content(prompt)

    with pytest.raises(code_tv.CodeError, match="changed while"):
        code_tv.write(project.folder, project.main, "x", Slow(block("    return 1", "    return 2")))
    assert project.main.read_text() == "typed meanwhile"


def test_screen_masks():
    chat = {"title": "WhatsApp", "exe": "WhatsApp.exe", "rect": (0, 0, 500, 500)}
    code = vscode("a.py - D - Visual Studio Code")[0]
    assert code_tv.screen_masks([code, chat], code) == ([chat["rect"]], code["rect"], [])
    assert code_tv.screen_masks([chat, code], code) == ([chat["rect"]], code["rect"], [chat["rect"]])
    assert code_tv.screen_masks([code, chat], None) == ([chat["rect"]], None, [])
    assert code_tv.screen_masks([chat, code], chat) == ([chat["rect"]], None, [])


def test_camera_needs_permission_and_stops():
    shots = []
    cam = code_tv.Camera(grab=lambda view: shots.append(view) or b"jpg")
    assert cam.wait(-1, 0.05)[1] == b"" and not shots
    cam.allow("editor")
    version, frame = cam.wait(cam._version, 3)
    assert frame == b"jpg" and shots[0] == "editor"
    assert code_tv.SENSOR in sensors.active()["screen"]
    sensors.stop_all(mic=False)
    until = time.monotonic() + 5
    while code_tv.SENSOR in sensors.active().get("screen", []) and time.monotonic() < until:
        time.sleep(0.05)
    assert code_tv.SENSOR not in sensors.active().get("screen", [])
    assert cam.wait(-1, 0.05)[1] == b""


def test_tv_routes(tmp_path, monkeypatch):
    monkeypatch.setattr(hud_mirror, "KEY_FILE", tmp_path / "key")
    monkeypatch.setattr(hud_mirror, "POLL_S", 0.2)
    monkeypatch.setattr(code_tv, "CAMERA", code_tv.Camera(grab=lambda view: b"jpg"))
    monkeypatch.setattr(hud_mirror, "code_source", lambda: (code_tv.BOARD, code_tv.CAMERA))
    m = hud_mirror.HudMirror(port=0)
    assert m.start()
    base = f"http://127.0.0.1:{m._server.server_address[1]}"
    try:
        with urllib.request.urlopen(f"{base}/tv?k={m.key}") as r:
            assert b"/tv/state" in r.read()
        with urllib.request.urlopen(f"{base}/tv/state?k={m.key}&v=x") as r:
            assert "status" in json.loads(r.read())
        with urllib.request.urlopen(f"{base}/tv/frame?k={m.key}") as r:
            assert r.status == 204
        code_tv.CAMERA.allow("editor")
        time.sleep(0.05)
        with urllib.request.urlopen(f"{base}/tv/frame?k={m.key}&v={code_tv.CAMERA._version}") as r:
            assert r.status == 200 and r.read() == b"jpg"
        for path in ("/tv", "/tv/state", "/tv/frame"):
            with pytest.raises(urllib.error.HTTPError):
                urllib.request.urlopen(f"{base}{path}?k=wrong")
    finally:
        code_tv.CAMERA.stop()
        m.stop()


def test_plugin(project, monkeypatch):
    from core import tv

    said, done = [], threading.Event()
    player = types.SimpleNamespace(request_say=lambda t: (said.append(t), done.set()))
    monkeypatch.setattr(code_tv, "open_editor", lambda *a: True)
    monkeypatch.setattr(code_tv, "compose", lambda rel, ins, old, model=None: old.replace("1", "2"))
    out = code_on_tv.run({"action": "write", "instruction": "x", "file": "main.py", "project": "demo"}, player)
    assert "main.py" in out and done.wait(5)
    assert "line 2" in said[0] and b"return 2" in project.main.read_bytes()
    assert code_on_tv.run({"action": "write"}) == "What should the code do?"
    monkeypatch.setattr(tv, "show_code", lambda: (False, "TV is not configured."))
    assert "Windows and K" in code_on_tv.run({"action": "show"})
    assert code_tv.CAMERA.view == "editor"
    code_on_tv.run({"action": "stop"})
    assert code_tv.CAMERA.view == ""


def test_the_tv_counts_as_showing_the_code_page_only_after_it_loads(monkeypatch, tmp_path):
    from core import tv

    monkeypatch.setattr(hud_mirror, "KEY_FILE", tmp_path / "key")
    m = hud_mirror.HudMirror(port=0)
    assert m.start()
    m.port = m._server.server_address[1]
    monkeypatch.setattr(hud_mirror, "mirror", lambda: m)
    monkeypatch.setattr(tv, "target", lambda: "127.0.0.1:5555")
    monkeypatch.setattr(tv, "_adb", lambda: "adb")
    monkeypatch.setattr(tv, "ARRIVE_S", 0.3)
    monkeypatch.setattr(tv, "_allow_through_firewall", lambda: None)
    loads = []

    def run(_adb, *args, timeout=8):
        if loads and "am start" in args[-1]:
            urllib.request.urlopen(f"http://127.0.0.1:{m.port}/tv?k={m.key}", timeout=3).read()
        return 0, "device" if "get-state" in args else ""

    monkeypatch.setattr(tv, "_run", run)
    try:
        assert tv.show_code()[0] is False
        loads.append(1)
        assert tv.show_code() == (True, "The code page is on the TV.")
    finally:
        m.stop()

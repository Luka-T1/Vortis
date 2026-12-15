import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from actions import dev_agent


def run(monkeypatch, which, files, project):
    calls = []
    monkeypatch.setattr(dev_agent.shutil, "which", lambda n: which)
    monkeypatch.setattr(Path, "is_file", lambda self: str(self) in files)
    monkeypatch.setattr(dev_agent.subprocess, "Popen", lambda *a, **k: calls.append((a, k)))
    monkeypatch.setattr(dev_agent.time, "sleep", lambda s: None)
    return dev_agent._open_vscode(Path(project)), calls


def test_no_vscode_returns_false(monkeypatch):
    ok, calls = run(monkeypatch, None, set(), "C:/p")
    assert ok is False and calls == []


def test_cmd_prefers_code_exe_and_never_uses_shell(monkeypatch):
    cmd = str(Path("C:/vs/bin/code.cmd"))
    exe = str(Path("C:/vs/Code.exe"))
    ok, calls = run(monkeypatch, cmd, {cmd, exe}, "C:/a & b")
    assert ok and calls[0][0][0] == [exe, str(Path("C:/a & b"))]
    assert not calls[0][1].get("shell")


def test_cmd_alone_refused_for_metacharacters(monkeypatch):
    cmd = str(Path("C:/vs/bin/code.cmd"))
    ok, calls = run(monkeypatch, cmd, {cmd}, "C:/a & b")
    assert ok is False and calls == []
    ok, calls = run(monkeypatch, cmd, {cmd}, "C:/plain")
    assert ok and calls[0][0][0][0] == cmd

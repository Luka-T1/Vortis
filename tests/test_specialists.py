import pytest

from core import pycalc, specialists
from providers.base import FunctionCall

DOC = """---
name: aero
title: Aerodynamics
description: Flow and downforce.
triggers: aero, downforce, drag, wind tunnel, reynolds
model: sonnet
---
Work like an aerodynamicist.
"""


def test_parse_reads_header_and_body():
    s = specialists.parse(DOC, "aero.md")
    assert s.name == "aero" and s.title == "Aerodynamics" and s.model == "sonnet"
    assert s.triggers == ["aero", "downforce", "drag", "wind tunnel", "reynolds"]
    assert s.tools == ["python"] and s.offline
    assert "aerodynamicist" in s.instructions


@pytest.mark.parametrize("bad, why", [
    ("no header", "no header"),
    ("---\nname: X!\n---\nbody", "name"),
    ("---\nname: ok\nmodel: gpt\n---\nbody", "model"),
    ("---\nname: ok\n---\n", "instructions"),
])
def test_parse_rejects(bad, why):
    with pytest.raises(ValueError, match=why):
        specialists.parse(bad)


def test_shipped_roster_loads_and_routes():
    roster = specialists.load([specialists.REPO_DIR], log=lambda m: pytest.fail(m))
    assert len(roster) >= 14
    assert specialists.pick("How much downforce does a front wing make at 250 km/h?", roster) == ["aero"]
    assert specialists.pick("Tune a PID controller for the motor", roster)[0] == "controls"
    assert specialists.pick("what is the weather", roster) == []
    assert specialists.resolve("Aerodynamics", roster) == "aero"


def test_agency_library_loads_and_routes():
    roster = specialists.load([specialists.REPO_DIR, specialists.REPO_DIR / "agency"],
                              log=lambda m: pytest.fail(m))
    assert len(roster) >= 36
    assert specialists.pick("design the agent team for my app", roster)[0] == "multi_agent"
    assert specialists.pick("reinforced concrete beam to eurocode", roster)[0] == "civil"
    assert specialists.pick("set up mqtt for my smart home", roster) == ["iot"]


def test_user_folder_overrides(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    a.mkdir(), b.mkdir()
    (a / "aero.md").write_text(DOC, encoding="utf-8")
    (b / "aero.md").write_text(DOC.replace("Aerodynamics", "Mine"), encoding="utf-8")
    (b / "broken.md").write_text("nothing", encoding="utf-8")
    seen = []
    roster = specialists.load([a, b], log=seen.append)
    assert roster["aero"].title == "Mine" and len(seen) == 1


def test_pycalc_runs_and_reports_errors():
    assert pycalc.run("print(2**10)") == "1024"
    assert "ZeroDivisionError" in pycalc.run("1/0")
    assert "no output" in pycalc.run("x = 1")


def test_pycalc_keeps_secrets_network_and_shell_out(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    (tmp_path / ".vortis").mkdir()
    (tmp_path / ".vortis" / "cloud-keys.env").write_text("KEY=abc", encoding="utf-8")
    leak = pycalc.run("import os\nprint(open(os.path.expanduser('~/.vortis/cloud-keys.env')).read())")
    assert "abc" not in leak and "PermissionError" in leak
    assert "PermissionError" in pycalc.run("import socket\nsocket.create_connection(('127.0.0.1', 9))")
    assert "PermissionError" in pycalc.run("import subprocess\nsubprocess.run(['python', '-V'])")
    outside = tmp_path / "out.txt"
    assert "PermissionError" in pycalc.run(f"open({str(outside)!r}, 'w').write('x')")
    assert not outside.exists()
    assert pycalc.run("open('local.txt', 'w').write('x')\nprint(open('local.txt').read())") == "x"


class FakeLLM:
    def __init__(self, script):
        self.script = list(script)
        self.seen = []

    def complete(self, messages, tools=None, **kw):
        self.seen.append((messages, tools, kw))
        return self.script.pop(0)


def test_ask_runs_tools_and_remembers():
    roster = {"aero": specialists.parse(DOC)}
    llm = FakeLLM([("", [FunctionCall(id="1", name="python", args={"code": "print(0.5*1.2*70**2)"})]),
                   ("About 2940 pascals.\n---\nq = 2940 Pa", [])])
    desk = specialists.Desk(roster, factory=lambda: llm, profile=lambda: "")
    text, online = desk.ask("aero", "dynamic pressure at 70 m/s?")
    assert online and text.startswith("About 2940")
    tool_msg = llm.seen[1][0][-1]
    assert tool_msg["role"] == "tool" and tool_msg["content"] == "2940.0"
    assert llm.seen[0][2]["model"] == "sonnet"
    llm.script = [("Again.", [])]
    desk.ask("aero", "and at 80?", deep=True)
    msgs, _, kw = llm.seen[-1]
    assert kw["model"] == "opus" and any(m["content"] == "dynamic pressure at 70 m/s?" for m in msgs)


def test_offline_fallback_marks_answer():
    roster = {"aero": specialists.parse(DOC)}

    def broken():
        raise RuntimeError("claude missing")

    desk = specialists.Desk(roster, factory=broken, offline=lambda s, q: "Roughly 3 kPa.", profile=lambda: "")
    text, online = desk.ask("aero", "q?")
    assert not online and "not checked) Roughly" in text or "nisu provereni) Roughly" in text


def test_panel_combines():
    roster = {n: specialists.parse(DOC.replace("name: aero", f"name: {n}")) for n in ("aero", "thermal")}
    made = []

    def factory():
        llm = FakeLLM([("answer", [])])
        made.append(llm)
        return llm

    desk = specialists.Desk(roster, factory=factory, profile=lambda: "")
    out = desk.panel("q", ["aero", "thermal", "nope"])
    assert out == "answer" and len(made) == 3

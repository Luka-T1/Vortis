import sys

from core import lan_access


def rule(text):
    return lan_access._parse_firewall_rule(text)


BLOCK = r"v2.31|Action=Block|Active=TRUE|Dir=In|Protocol=6|App=C:\Py\pythonw.exe|Name=pythonw.exe|Desc=x|"


def test_registry_rule_is_read():
    r = rule(BLOCK)
    assert r["action"] == "Block" and r["app"] == r"C:\Py\pythonw.exe" and r["name"] == "pythonw.exe"


def test_only_blocks_on_our_interpreters_count():
    rules = [rule(BLOCK), rule(BLOCK), rule(BLOCK.replace("Block", "Allow")),
             rule(BLOCK.replace("pythonw.exe", "game.exe"))]
    assert lan_access._blocks_in(rules, [r"c:\py\PYTHONW.EXE"]) == [("pythonw.exe", r"c:\py\pythonw.exe")]


def test_the_base_interpreter_of_a_venv_is_included(monkeypatch, tmp_path):
    base, venv = tmp_path / "base", tmp_path / "venv"
    for d in (base, venv):
        d.mkdir()
        for n in ("python.exe", "pythonw.exe"):
            (d / n).write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(venv / "pythonw.exe"))
    monkeypatch.setattr(sys, "_base_executable", str(base / "pythonw.exe"), raising=False)
    assert {str(base / "python.exe"), str(base / "pythonw.exe")} <= set(lan_access._interpreters())


def test_each_port_is_asked_for_once(monkeypatch):
    asked = []
    monkeypatch.setattr(lan_access, "_ACCESS_ASKED", set())
    monkeypatch.setattr(lan_access, "_ensure_network_access", lambda *p: asked.append(p))
    lan_access.fix_network_access(1, 2)
    lan_access.fix_network_access(2, 3)
    lan_access.fix_network_access(1, 2, 3)
    assert asked == [(1, 2), (3,)]

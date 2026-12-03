import json
import time

import pytest

from core import session_rules as sr
from plugins import session_rules as plugin


@pytest.fixture(autouse=True)
def _tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(sr, "PATH", tmp_path / "rules.json")
    monkeypatch.setattr(sr, "_listeners", [])


def test_rules_persist_and_appear_in_block():
    plugin.run({"action": "add", "rule": "Stay silent unless I state something wrong.", "quiet": True})
    plugin.run({"action": "language", "language": "Serbian"})
    assert sr.rules() == ["Stay silent unless I state something wrong."]
    assert sr.quiet() and sr.language() == "Serbian"
    text = sr.block()
    assert "[SESSION RULES]" in text and "1. Stay silent" in text and "QUIET" in text


def test_duplicate_rule_is_kept_once_and_listener_fires():
    hits = []
    sr.on_change(lambda: hits.append(1))
    sr.add("Explain step by step.")
    sr.add("explain step by step.")
    assert sr.rules() == ["Explain step by step."]
    assert len(hits) == 2


def test_remove_quiet_off_and_clear():
    sr.add("A rule", True)
    sr.add("Another rule")
    assert "No rule" in plugin.run({"action": "remove", "rule": "missing"})
    plugin.run({"action": "remove", "rule": "1"})
    assert sr.rules() == ["Another rule"]
    plugin.run({"action": "quiet_off"})
    assert not sr.quiet()
    plugin.run({"action": "clear"})
    assert plugin.run({"action": "list"}) == "No session rules are set."


def test_rules_expire_after_idle(tmp_path):
    sr.add("Old rule")
    data = json.loads(sr.PATH.read_text(encoding="utf-8"))
    data["touched"] = time.time() - sr.IDLE_RESET - 5
    sr.PATH.write_text(json.dumps(data), encoding="utf-8")
    assert sr.rules() == []
    assert "[SESSION RULES]" not in sr.block()
    assert "CORRECTING THE USER" in sr.block()


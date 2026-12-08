from __future__ import annotations

import pytest

from vortis.prompt.builder import SystemPromptBuilder
from vortis.prompt.session_rules import (
    IDLE_RESET_SECONDS,
    MAX_RULES,
    SERBIAN_GUIDANCE,
    SessionRules,
)
from vortis.tools.session_rules import SessionRulesTool


class Clock:
    def __init__(self) -> None:
        self.now = 1_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def rules(tmp_path, clock):
    return SessionRules(tmp_path / "rules.json", clock=clock)


def test_empty_store_has_no_section(rules):
    assert rules.section() == ""


def test_rules_appear_in_section(rules):
    rules.add("Answer in one sentence")
    section = rules.section()
    assert section.startswith("## Session Rules")
    assert "- Answer in one sentence" in section


def test_duplicate_rule_is_not_added(rules):
    assert rules.add("Be brief")
    assert not rules.add("be brief")
    assert rules.rules() == ["Be brief"]


def test_rule_count_is_capped(rules):
    for i in range(MAX_RULES + 3):
        rules.add(f"rule {i}")
    assert len(rules.rules()) == MAX_RULES
    assert rules.rules()[-1] == f"rule {MAX_RULES + 2}"


def test_rules_expire_after_idle_time(rules, clock):
    rules.add("Be brief")
    clock.now += IDLE_RESET_SECONDS + 1
    assert rules.rules() == []


def test_serbian_language_adds_ekavian_guidance(rules):
    rules.set_language("srpski")
    section = rules.section()
    assert "Answer in srpski" in section
    assert SERBIAN_GUIDANCE in section


def test_remove_and_clear(rules):
    rules.add("Call me Luka")
    rules.add("Be brief")
    assert rules.remove("luka") == ["Call me Luka"]
    assert rules.clear() == 1


def test_empty_rule_is_rejected(rules):
    with pytest.raises(ValueError):
        rules.add("   ")


def test_tool_actions(rules):
    tool = SessionRulesTool(store=rules)
    assert tool.execute(action="add", text="Be brief").success
    assert "Be brief" in tool.execute(action="list").content
    assert tool.execute(action="language", text="Serbian").success
    assert tool.execute(action="quiet", on=True).content == "Quiet mode on."
    assert "Quiet mode is on" in tool.execute(action="list").content
    assert not tool.execute(action="remove", text="nothing like it").success
    assert not tool.execute(action="dance").success


def test_builder_puts_rules_in_dynamic_suffix(monkeypatch, rules):
    rules.add("Never use emoji")
    monkeypatch.setattr(
        "vortis.prompt.session_rules.current_section", lambda: rules.section()
    )
    builder = SystemPromptBuilder(agent_template="You are Vortis.")
    prompt = builder.build()
    assert prompt.startswith("You are Vortis.")
    assert "- Never use emoji" in prompt
    names = {s.name: s.cache_segment for s in builder.sections()}
    assert names["session_rules"] == "dynamic_suffix"

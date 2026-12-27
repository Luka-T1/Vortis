import json
from pathlib import Path

import pytest

from core import claude_talk, usage
from core.operate import tools
from providers.llm_claude_account import ClaudeAccountLLM

FAKE = Path(__file__).with_name("fake_agent_sdk.mjs").as_uri()


@pytest.fixture
def talk(tmp_path, monkeypatch):
    record = tmp_path / "record.json"
    monkeypatch.setenv("CLAUDE_RUNNER_SDK", FAKE)
    monkeypatch.setenv("FAKE_SDK_RECORD", str(record))
    monkeypatch.setattr(claude_talk, "STATE", tmp_path / "talk.json")
    monkeypatch.setattr(claude_talk, "_llm", None)
    monkeypatch.setattr(usage, "CONTEXT", {})
    from providers import registry

    made = []
    monkeypatch.setattr(registry, "build", lambda name, cfg: made.append(ClaudeAccountLLM(cfg)) or made[-1])

    class Talk:
        ask = staticmethod(lambda text, **kw: claude_talk.ask(text, log=lambda m: None, **kw))
        sessions = staticmethod(lambda: json.loads(record.read_text()))

        @staticmethod
        def restart():
            made[-1].close()
            monkeypatch.setattr(claude_talk, "_llm", None)

    yield Talk
    for llm in made:
        llm.close()


def test_follow_up_stays_in_the_same_warm_session(talk):
    assert talk.ask("zdravo") == "Hello, there."
    talk.ask("a sada")
    sessions = talk.sessions()
    assert len(sessions) == 1 and sessions[0]["prompts"] == ["zdravo", "a sada"]
    options = sessions[0]["options"]
    assert options["persistSession"] is True and options["strictMcpConfig"] is True
    assert options["permissionMode"] == "dontAsk" and "resume" not in options


def test_conversation_continues_after_a_restart(talk):
    talk.ask("zdravo")
    talk.restart()
    talk.ask("gde smo stali")
    last = talk.sessions()[-1]
    assert last["options"]["resume"] == "kept-1" and last["prompts"] == ["gde smo stali"]


def test_conversation_survives_the_idle_shutdown(talk):
    talk.ask("zdravo")
    claude_talk._llm._runner.close()
    talk.ask("dalje")
    assert talk.sessions()[-1]["options"]["resume"] == "kept-1"


def test_a_lost_conversation_starts_over(talk):
    claude_talk._write("gone")
    assert talk.ask("zdravo") == "Hello, there."
    assert claude_talk._read() == "kept-1"


def test_new_conversation_forgets_the_old_one(talk):
    talk.ask("zdravo")
    claude_talk.new()
    talk.ask("nova tema")
    assert "resume" not in talk.sessions()[-1]["options"]


def test_long_conversation_moves_on_with_a_summary(talk, monkeypatch):
    talk.ask("zdravo")
    usage.CONTEXT["talk"] = claude_talk.ROLL_AT + 1
    talk.ask("dalje")
    last = talk.sessions()[-1]
    assert "resume" not in last["options"]
    assert last["prompts"][0].startswith("Summary of our conversation") and last["prompts"][0].endswith("dalje")


def test_only_listed_tools_run(talk, monkeypatch):
    ran = []
    monkeypatch.setattr(tools, "call", lambda name, args: ran.append(name) or "ok")
    assert "Unknown tool open_app" in talk.ask("open notepad")
    assert ran == []
    monkeypatch.setattr(claude_talk, "TOOLS", ("open_app",))
    assert "Result: ok" in talk.ask("open notepad again")
    assert ran == ["open_app"]


def test_side_calls_are_not_kept_on_disk(talk):
    llm = claude_talk._model()
    llm.persist = False
    llm.complete([{"role": "user", "content": "hello"}])
    assert talk.sessions()[-1]["options"]["persistSession"] is False


def test_screen_and_camera_are_not_offered():
    assert not [n for n in claude_talk.TOOLS if n.startswith("screen")]
    assert set(claude_talk.TOOLS) <= set(tools.HANDLERS)


def test_plugin_asks_before_going_over_the_daily_limit(monkeypatch):
    from core import confirm, lifecycle
    from plugins import claude_talk as plugin

    started = []
    monkeypatch.setattr(lifecycle, "spawn", lambda *a, **k: started.append(a))
    monkeypatch.setattr(usage, "over_budget", lambda extra=0: True)
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", lambda t, d: None)
    assert plugin.run({"message": "zdravo"}).startswith("[CONFIRMATION_PENDING]") and not started
    monkeypatch.setattr(usage, "over_budget", lambda extra=0: False)
    plugin.run({"message": "zdravo"})
    assert started

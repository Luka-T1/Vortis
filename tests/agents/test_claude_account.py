"""Tests for the Claude account agent and its loopback tool bridge."""

from __future__ import annotations

import json
import shutil
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from vortis.agents._stubs import AgentContext, AgentResult
from vortis.agents.claude_account import ClaudeAccountAgent, compose_prompt
from vortis.agents.claude_code import _RUNNER_SRC
from vortis.agents.tool_bridge import ToolBridge
from vortis.core.config import ClaudeConfig
from vortis.core.registry import AgentRegistry
from vortis.core.types import Message, Role, ToolResult
from vortis.tools._stubs import BaseTool, ToolSpec

FAKE_SDK = Path(__file__).with_name("fake_claude_sdk.mjs")


class EchoTool(BaseTool):
    tool_id = "echo"

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="echo",
            description="Echo text back.",
            parameters={"type": "object", "properties": {"text": {"type": "string"}}},
        )

    def execute(self, **params) -> ToolResult:
        return ToolResult(tool_name="echo", content=f"echo:{params.get('text', '')}")


def _post(bridge: ToolBridge, body, token: str | None = None):
    req = urllib.request.Request(
        bridge.url,
        data=json.dumps(body).encode(),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token or bridge.token}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=5) as res:
        raw = res.read()
        return res.status, (json.loads(raw) if raw else None)


@pytest.fixture
def bridge():
    agent = ClaudeAccountAgent(
        MagicMock(), "local", tools=[EchoTool()], settings=ClaudeConfig()
    )
    instance = ToolBridge(agent._tools, agent._executor.execute)
    yield instance
    instance.close()


class TestToolBridge:
    def test_lists_and_calls_tools(self, bridge):
        status, init = _post(
            bridge,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            },
        )
        assert status == 200
        assert init["result"]["protocolVersion"] == "2025-06-18"

        _, listed = _post(bridge, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        assert [t["name"] for t in listed["result"]["tools"]] == ["echo"]

        _, called = _post(
            bridge,
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "echo", "arguments": {"text": "x"}},
            },
        )
        assert called["result"] == {
            "content": [{"type": "text", "text": "echo:x"}],
            "isError": False,
        }

    def test_notifications_are_accepted_without_body(self, bridge):
        status, body = _post(
            bridge, {"jsonrpc": "2.0", "method": "notifications/initialized"}
        )
        assert status == 202
        assert body is None

    def test_rejects_wrong_token(self, bridge):
        with pytest.raises(urllib.error.HTTPError) as err:
            _post(
                bridge,
                {"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
                token="nope",
            )
        assert err.value.code == 401

    def test_unknown_tool_and_method(self, bridge):
        _, unknown = _post(
            bridge,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "rm", "arguments": {}},
            },
        )
        assert unknown["error"]["code"] == -32602
        _, missing = _post(
            bridge, {"jsonrpc": "2.0", "id": 2, "method": "resources/list"}
        )
        assert missing["error"]["code"] == -32601

    def test_binds_to_loopback(self, bridge):
        assert bridge.url.startswith("http://127.0.0.1:")


class TestComposePrompt:
    def test_single_message_is_passed_through(self):
        assert (
            compose_prompt([Message(role=Role.USER, content="Koliko je 2+2?")])
            == "Koliko je 2+2?"
        )

    def test_history_is_folded_before_latest_request(self):
        prompt = compose_prompt(
            [
                Message(role=Role.USER, content="Simuliraj kosi hitac"),
                Message(role=Role.ASSISTANT, content="Otvorio sam simulaciju."),
                Message(role=Role.USER, content="A pod uglom od 60?"),
            ]
        )
        assert prompt.startswith("Earlier in this conversation:")
        assert "User: Simuliraj kosi hitac" in prompt
        assert "Assistant: Otvorio sam simulaciju." in prompt
        assert prompt.endswith("Current request:\nA pod uglom od 60?")


@pytest.fixture(autouse=True)
def _simple_agent():
    from vortis.agents.simple import SimpleAgent

    AgentRegistry.register_value("simple", SimpleAgent)


def _agent(**settings) -> ClaudeAccountAgent:
    engine = MagicMock()
    engine.engine_id = "mock"
    return ClaudeAccountAgent(
        engine,
        "qwen3.5:2b",
        tools=[EchoTool()],
        settings=ClaudeConfig(**settings),
    )


def _done(content: str, **metadata) -> dict:
    return {
        "event": "done",
        "content": content,
        "tool_results": [],
        "metadata": {"turns": 1, **metadata},
    }


class TestClaudeAccountAgent:
    def test_is_registered_and_accepts_tools(self):
        AgentRegistry.register_value("claude_account", ClaudeAccountAgent)
        assert AgentRegistry.get("claude_account") is ClaudeAccountAgent
        assert ClaudeAccountAgent.accepts_tools is True
        assert ClaudeAccountAgent.streams_deltas is True

    def test_sends_model_system_prompt_and_bridge(self):
        agent = _agent(model="opus", fast_model="", web=False)
        ctx = AgentContext()
        ctx.conversation.add(Message(role=Role.SYSTEM, content="Ti si Jarvis."))
        deltas = []
        with patch.object(agent._runner, "request") as request:
            request.return_value = _done("Četiri.")
            result = agent.run("Koliko je 2+2?", context=ctx, on_delta=deltas.append)
        agent.close()

        payload = request.call_args.args[0]
        config = payload["config"]
        assert payload["model"] == "opus"
        assert payload["effort"] == "medium"
        assert payload["prompt"] == "Koliko je 2+2?"
        assert config["web"] is False
        assert "Ti si Jarvis." in config["system_prompt"]
        assert "simulate" in config["system_prompt"]
        assert config["mcp"]["url"].startswith("http://127.0.0.1:")
        assert config["mcp"]["token"]
        assert request.call_args.kwargs["on_delta"] == deltas.append
        assert result.content == "Četiri."
        assert result.metadata["engine"] == "claude_account"

    def test_routes_quick_questions_to_the_fast_model(self):
        agent = _agent()
        assert agent.choose_model("Koliko je sati?") == ("sonnet", "low")
        assert agent.choose_model("Simuliraj kosi hitac") == ("opus", "medium")
        assert agent.choose_model("x" * 400) == ("opus", "medium")
        assert _agent(fast_model="").choose_model("Ćao") == ("opus", "medium")

    def test_continues_the_session_with_only_the_new_message(self):
        agent = _agent()
        with patch.object(agent._runner, "request") as request:
            request.return_value = _done("Prvi odgovor.")
            agent.run("Prvo pitanje")
            ctx = AgentContext()
            ctx.conversation.add(Message(role=Role.USER, content="Prvo pitanje"))
            ctx.conversation.add(Message(role=Role.ASSISTANT, content="Prvi odgovor."))
            request.return_value = _done("Drugi odgovor.")
            agent.run("Drugo pitanje", context=ctx)
            other = AgentContext()
            other.conversation.add(Message(role=Role.USER, content="Nešto drugo"))
            other.conversation.add(Message(role=Role.ASSISTANT, content="Da."))
            agent.run("Treće pitanje", context=other)
        agent.close()

        first, second, third = (c.args[0] for c in request.call_args_list)
        assert second["session"] == first["session"]
        assert second["prompt"] == "Drugo pitanje"
        assert third["session"] != first["session"]
        assert third["prompt"].startswith("Earlier in this conversation:")

    def test_falls_back_to_local_agent_and_backs_off(self):
        agent = _agent(fallback_agent="simple")
        fallback = MagicMock()
        fallback.run.side_effect = lambda *a, **k: AgentResult(
            content="lokalno", turns=1
        )
        agent._fallback = fallback
        with patch.object(agent._runner, "request") as request:
            request.return_value = {
                "event": "error",
                "content": "Not logged in · Please run /login",
                "metadata": {"error": True, "auth_error": True},
            }
            first = agent.run("zdravo")
            second = agent.run("opet")
        agent.close()

        assert first.content == "lokalno"
        assert first.metadata["fallback"] == "simple"
        assert "login" in first.metadata["fallback_reason"]
        assert request.call_count == 1
        assert second.content == "lokalno"
        assert fallback._model == "qwen3.5:2b"
        assert agent._session is None

    def test_missing_node_uses_fallback(self):
        agent = _agent(fallback_agent="simple")
        agent._fallback = MagicMock(
            run=MagicMock(return_value=AgentResult(content="ok"))
        )
        with patch(
            "vortis.agents.claude_account.ensure_runner",
            side_effect=RuntimeError("ClaudeCodeAgent requires Node.js (>=22)."),
        ):
            result = agent.run("zdravo")
        assert result.content == "ok"
        assert "Node.js" in result.metadata["fallback_reason"]

    def test_reports_error_without_fallback(self):
        agent = _agent(fallback_agent="")
        with patch(
            "vortis.agents.claude_account.ensure_runner",
            side_effect=RuntimeError("no node"),
        ):
            result = agent.run("zdravo")
        assert result.metadata["error"] is True
        assert "no node" in result.content

    def test_builds_registered_fallback_with_shared_tools(self):
        agent = _agent(fallback_agent="simple")
        fallback = agent._fallback_agent()
        assert fallback is not None
        assert fallback.agent_id == "simple"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
class TestAccountRunner:
    def _runner(self, tmp_path: Path) -> Path:
        shutil.copy2(_RUNNER_SRC / "account.mjs", tmp_path / "account.mjs")
        sdk = tmp_path / "node_modules" / "@anthropic-ai" / "claude-agent-sdk"
        sdk.mkdir(parents=True)
        (sdk / "package.json").write_text(
            '{"name":"@anthropic-ai/claude-agent-sdk","version":"0.3.237","type":"module","main":"index.js"}'
        )
        shutil.copy2(FAKE_SDK, sdk / "index.js")
        return tmp_path

    def test_streams_and_keeps_one_session_warm(self, tmp_path, monkeypatch):
        runner = self._runner(tmp_path)
        record = tmp_path / "record.json"
        monkeypatch.setenv("FAKE_SDK_RECORD", str(record))
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-should-not-be-used")
        agent = _agent()
        deltas: list[str] = []
        with patch(
            "vortis.agents.claude_account.ensure_runner",
            return_value=(shutil.which("node"), runner),
        ):
            result = agent.run("Simuliraj hitac", on_delta=deltas.append)
            ctx = AgentContext()
            ctx.conversation.add(Message(role=Role.USER, content="Simuliraj hitac"))
            ctx.conversation.add(Message(role=Role.ASSISTANT, content="Gotovo."))
            second = agent.run("Hvala", context=ctx)
            pid = agent._runner._proc.pid
        agent.close()

        assert result.content == "Gotovo."
        assert "".join(deltas) == "Gotovo."
        assert result.metadata["model"] == "opus"
        assert result.metadata["total_tokens"] == 14
        assert [(t.tool_name, t.content, t.success) for t in result.tool_results] == [
            ("echo", "echo:hi", True)
        ]
        assert second.content == "Odgovor 2."
        assert pid
        sessions = json.loads(record.read_text())
        assert len(sessions) == 1
        seen = sessions[0]
        assert seen["prompts"] == ["Simuliraj hitac", "Hvala"]
        assert seen["models"] == ["opus", "sonnet"]
        assert seen["efforts"] == ["low"]
        assert "ANTHROPIC_API_KEY" not in seen["env"]
        assert seen["options"]["settingSources"] == []
        assert seen["options"]["tools"] == ["WebSearch", "WebFetch"]
        assert seen["options"]["effort"] == "medium"
        assert seen["options"]["allowedTools"] == [
            "mcp__vortis",
            "WebSearch",
            "WebFetch",
        ]

    def test_marks_login_errors(self, tmp_path, monkeypatch):
        runner = self._runner(tmp_path)
        monkeypatch.setenv("FAKE_SDK_FAIL", "Not logged in · Please run /login")
        agent = _agent(fallback_agent="")
        with patch(
            "vortis.agents.claude_account.ensure_runner",
            return_value=(shutil.which("node"), runner),
        ):
            result = agent.run("zdravo")
        agent.close()
        assert result.metadata["error"] is True
        assert "login" in result.content
        assert agent._unavailable_until > 0

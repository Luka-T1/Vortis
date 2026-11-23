"""Claude through the user's own signed-in Claude account.

Runs the Claude Agent SDK with the account the Claude Code CLI is logged in
with, so no API key is needed. Vortis tools are offered to Claude through a
loopback MCP bridge and still run through this agent's ``ToolExecutor``.
When Claude cannot be reached the request is answered by a local fallback
agent on the configured engine, so Vortis keeps working offline.
"""

from __future__ import annotations

import inspect
import json
import logging
import queue
import re
import subprocess
import threading
import time
import uuid
from collections import deque
from typing import Any, Callable, Dict, List, Optional, Tuple

from vortis.agents._stubs import AgentContext, AgentResult, ToolUsingAgent
from vortis.agents.claude_code import ensure_runner
from vortis.agents.tool_bridge import ToolBridge
from vortis.core.config import ClaudeConfig, load_config
from vortis.core.events import EventBus
from vortis.core.registry import AgentRegistry
from vortis.core.types import Role, ToolResult
from vortis.engine._stubs import InferenceEngine

logger = logging.getLogger(__name__)

TOOL_GUIDANCE = (
    "You run inside Vortis, the user's personal assistant, and reach the user's "
    "screens and devices only through the Vortis tools. Use them instead of "
    "estimating: calculator for arithmetic, simulate whenever the user asks to "
    "simulate, compare scenarios, see how one quantity depends on another or "
    "asks 'what if', and show_on_screen for charts, tables and longer material. "
    "Build simulations from correct equations with realistic default values and "
    "slider ranges, then explain the numbers the tool returns. Reply in the "
    "language of the user's message."
)
HISTORY_TURNS = 12
HISTORY_CHARS = 4000
AUTH_RETRY_SECONDS = 300
FAILURE_RETRY_SECONDS = 30
READY_TIMEOUT = 60
SESSION_MESSAGES = 40
FAST_PROMPT_CHARS = 160
EVENT_PREFIX = "VX "
HEAVY = re.compile(
    r"simul|izra[cč]un|ra[cč]una|analiz|uporedi|pored|objasn|dokaz|proje|"
    r"kod\b|koda|program|skript|grafik|graf\b|dijagram|optimi|integral|izvod|"
    r"jedna[cč]in|formul|inventor|model|plan|dizajn|zadatak|"
    r"calculat|compute|analy|compare|explain|prove|code|script|chart|plot|"
    r"equation|design|derive|solve|reši|resi",
    re.IGNORECASE,
)
Dialogue = List[Tuple[str, str]]


class RunnerError(RuntimeError):
    """The Claude runner process failed or stopped answering."""


class AccountRunner:
    """A long-lived Node process that keeps Claude sessions warm.

    Requests and events are JSON lines; events start with ``EVENT_PREFIX`` so
    stray output from the SDK never breaks the protocol.
    """

    def __init__(self) -> None:
        self._proc: Optional[subprocess.Popen] = None
        self._events: "queue.Queue[Optional[Dict[str, Any]]]" = queue.Queue()
        self._stderr: deque = deque(maxlen=40)
        self._lock = threading.Lock()

    @property
    def alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None

    def start(self) -> None:
        if self.alive:
            return
        self.close()
        node, runner_dir = ensure_runner()
        self._events = queue.Queue()
        self._stderr.clear()
        proc = subprocess.Popen(
            [node, "account.mjs"],
            cwd=str(runner_dir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )
        self._proc = proc
        threading.Thread(
            target=self._read_events, args=(proc, self._events), daemon=True
        ).start()
        threading.Thread(target=self._read_stderr, args=(proc,), daemon=True).start()
        deadline = time.monotonic() + READY_TIMEOUT
        while True:
            event = self._next(deadline)
            if event.get("event") == "ready":
                return

    def request(
        self,
        payload: Dict[str, Any],
        timeout: float,
        on_delta: Optional[Callable[[str], None]] = None,
        on_tool: Optional[Callable[[str], None]] = None,
    ) -> Dict[str, Any]:
        with self._lock:
            self.start()
            request_id = uuid.uuid4().hex
            self._send({**payload, "id": request_id})
            deadline = time.monotonic() + timeout
            while True:
                try:
                    event = self._next(deadline)
                except RunnerError:
                    self.close()
                    raise
                if event.get("id") != request_id:
                    continue
                kind = event.get("event")
                if kind == "delta":
                    if on_delta is not None and event.get("text"):
                        on_delta(event["text"])
                elif kind == "tool":
                    if on_tool is not None:
                        on_tool(str(event.get("name", "")))
                elif kind in ("done", "error"):
                    return event

    def close_session(self) -> None:
        if self.alive:
            try:
                self._send({"type": "close"})
            except RunnerError:
                self.close()

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc is None:
            return
        try:
            if proc.stdin:
                proc.stdin.close()
            proc.wait(timeout=3)
        except Exception:
            proc.kill()

    def _send(self, payload: Dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None:
            raise RunnerError("Claude runner is not running")
        try:
            proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
            proc.stdin.flush()
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise RunnerError(f"Claude runner stopped: {self._tail()}") from exc

    def _next(self, deadline: float) -> Dict[str, Any]:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            self.close()
            raise RunnerError("Claude did not answer in time")
        try:
            event = self._events.get(timeout=remaining)
        except queue.Empty:
            self.close()
            raise RunnerError("Claude did not answer in time") from None
        if event is None:
            raise RunnerError(f"Claude runner stopped: {self._tail()}")
        return event

    def _tail(self) -> str:
        return " ".join(self._stderr).strip()[-500:] or "no output"

    @staticmethod
    def _read_events(proc: subprocess.Popen, events: "queue.Queue") -> None:
        assert proc.stdout is not None
        for line in proc.stdout:
            if not line.startswith(EVENT_PREFIX):
                continue
            try:
                events.put(json.loads(line[len(EVENT_PREFIX) :]))
            except json.JSONDecodeError:
                continue
        events.put(None)

    def _read_stderr(self, proc: subprocess.Popen) -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            self._stderr.append(line.rstrip())


@AgentRegistry.register("claude_account")
class ClaudeAccountAgent(ToolUsingAgent):
    """Answer with Claude on the user's account, falling back to a local agent."""

    agent_id = "claude_account"
    streams_deltas = True

    def __init__(
        self,
        engine: InferenceEngine,
        model: str,
        *,
        tools: Optional[List[Any]] = None,
        bus: Optional[EventBus] = None,
        max_turns: Optional[int] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        capability_policy: Optional[Any] = None,
        rate_limiter: Optional[Any] = None,
        agent_id: Optional[str] = None,
        prompt_builder: Optional[Any] = None,
        settings: Optional[ClaudeConfig] = None,
    ) -> None:
        super().__init__(
            engine,
            model,
            tools=tools,
            bus=bus,
            max_turns=max_turns,
            temperature=temperature,
            max_tokens=max_tokens,
            capability_policy=capability_policy,
            rate_limiter=rate_limiter,
            agent_id=agent_id,
            prompt_builder=prompt_builder,
        )
        if settings is None:
            try:
                settings = load_config().claude
            except Exception:
                settings = ClaudeConfig()
        self._settings = settings
        self._bridge: Optional[ToolBridge] = None
        self._fallback: Optional[Any] = None
        self._unavailable_until = 0.0
        self._lock = threading.Lock()
        self._runner = AccountRunner()
        self._session: Optional[str] = None
        self._session_system = ""
        self._seen: Dialogue = []

    def run(
        self,
        input: str,
        context: Optional[AgentContext] = None,
        **kwargs: Any,
    ) -> AgentResult:
        if time.monotonic() < self._unavailable_until:
            return self._run_fallback(
                input, context, "Claude is temporarily unavailable"
            )

        self._emit_turn_start(input)
        messages = self._build_messages(input, context)
        try:
            result = self._run_claude(messages, kwargs.get("on_delta"))
        except Exception as exc:
            logger.warning("Claude account request failed: %s", exc)
            self._emit_turn_end(turns=1, error=True)
            self._unavailable_until = time.monotonic() + FAILURE_RETRY_SECONDS
            return self._run_fallback(input, context, str(exc))

        if result.metadata.get("error"):
            self._emit_turn_end(turns=result.turns, error=True)
            delay = (
                AUTH_RETRY_SECONDS
                if result.metadata.get("auth_error")
                else FAILURE_RETRY_SECONDS
            )
            self._unavailable_until = time.monotonic() + delay
            return self._run_fallback(input, context, result.content)

        self._emit_turn_end(turns=result.turns)
        return result

    def close(self) -> None:
        self._runner.close()
        self._session = None
        if self._bridge is not None:
            self._bridge.close()
            self._bridge = None

    def _tool_bridge(self) -> Optional[ToolBridge]:
        if not self._tools:
            return None
        with self._lock:
            if self._bridge is None:
                self._bridge = ToolBridge(self._tools, self._executor.execute)
                self._bridge.start()
            return self._bridge

    def choose_model(self, text: str) -> Tuple[str, str]:
        """Pick the fast or the strong model for a request."""
        settings = self._settings
        if (
            settings.fast_model
            and len(text) <= FAST_PROMPT_CHARS
            and not HEAVY.search(text)
        ):
            return settings.fast_model, settings.fast_effort or settings.effort
        return settings.model, settings.effort

    def _run_claude(
        self,
        messages: List[Any],
        on_delta: Optional[Callable[[str], None]] = None,
    ) -> AgentResult:
        system_parts = [TOOL_GUIDANCE]
        system_parts.extend(
            m.text for m in messages if m.role == Role.SYSTEM and m.text
        )
        system_prompt = "\n\n".join(system_parts)
        dialogue = [
            m for m in messages if m.role in (Role.USER, Role.ASSISTANT) and m.text
        ]
        turns: Dialogue = [(m.role.value, m.text) for m in dialogue]
        if not turns:
            raise RunnerError("nothing to answer")
        model, effort = self.choose_model(turns[-1][1])

        if self._continues(turns[:-1], system_prompt):
            prompt = turns[-1][1]
        else:
            self._runner.close_session()
            self._session = uuid.uuid4().hex
            self._session_system = system_prompt
            prompt = compose_prompt(dialogue)

        config: Dict[str, Any] = {
            "system_prompt": system_prompt,
            "model": model,
            "effort": effort,
            "max_turns": self._settings.max_turns,
            "web": self._settings.web,
        }
        bridge = self._tool_bridge()
        if bridge is not None:
            config["mcp"] = {"url": bridge.url, "token": bridge.token}

        try:
            event = self._runner.request(
                {
                    "session": self._session,
                    "config": config,
                    "model": model,
                    "effort": effort,
                    "prompt": prompt,
                },
                timeout=self._settings.timeout,
                on_delta=on_delta,
            )
        except Exception:
            self._session = None
            raise

        metadata = dict(event.get("metadata") or {})
        metadata["engine"] = "claude_account"
        content = str(event.get("content") or "")
        if event.get("event") == "error":
            self._session = None
            metadata["error"] = True
            return AgentResult(content=content, turns=1, metadata=metadata)

        self._seen = turns + [(Role.ASSISTANT.value, content)]
        tool_results = [
            ToolResult(
                tool_name=str(item.get("tool_name", "")),
                content=str(item.get("content", "")),
                success=bool(item.get("success", True)),
            )
            for item in event.get("tool_results") or []
        ]
        return AgentResult(
            content=content,
            tool_results=tool_results,
            turns=int(metadata.get("turns") or 1),
            metadata=metadata,
        )

    def _continues(self, history: Dialogue, system_prompt: str) -> bool:
        if not self._session or system_prompt != self._session_system:
            return False
        if len(self._seen) + 1 > SESSION_MESSAGES:
            return False
        return _users(history) == _users(self._seen) and len(history) == len(self._seen)

    def _run_fallback(
        self,
        input: str,
        context: Optional[AgentContext],
        reason: str,
    ) -> AgentResult:
        fallback = self._fallback_agent()
        if fallback is None:
            return AgentResult(
                content=f"Claude is not available: {reason}",
                turns=1,
                metadata={"error": True, "engine": "claude_account"},
            )
        fallback._model = self._model
        result = fallback.run(input, context=context)
        result.metadata["fallback"] = self._settings.fallback_agent
        result.metadata["fallback_reason"] = reason[:300]
        return result

    def _fallback_agent(self) -> Optional[Any]:
        name = self._settings.fallback_agent
        if not name or name == self.agent_id or not AgentRegistry.contains(name):
            return None
        with self._lock:
            if self._fallback is None:
                cls = AgentRegistry.get(name)
                candidates = {
                    "tools": self._tools,
                    "bus": self._bus,
                    "max_turns": self._max_turns,
                    "temperature": self._temperature,
                    "max_tokens": self._max_tokens,
                    "capability_policy": self._capability_policy,
                    "rate_limiter": self._rate_limiter,
                    "agent_id": self._runtime_agent_id,
                    "prompt_builder": self._prompt_builder,
                }
                accepted = inspect.signature(cls.__init__).parameters
                kwargs = {
                    key: value
                    for key, value in candidates.items()
                    if key in accepted and value is not None
                }
                self._fallback = cls(self._engine, self._model, **kwargs)
            return self._fallback


def _users(turns: Dialogue) -> List[str]:
    return [" ".join(text.split()) for role, text in turns if role == Role.USER.value]


def compose_prompt(dialogue: List[Any]) -> str:
    """Fold earlier turns into one prompt that ends with the newest request."""
    if not dialogue:
        return ""
    *history, latest = dialogue[-HISTORY_TURNS:]
    if not history:
        return latest.text
    lines = ["Earlier in this conversation:"]
    for message in history:
        speaker = "User" if message.role == Role.USER else "Assistant"
        lines.append(f"{speaker}: {message.text[:HISTORY_CHARS]}")
    lines.append("")
    lines.append("Current request:")
    lines.append(latest.text)
    return "\n".join(lines)


__all__ = ["AccountRunner", "ClaudeAccountAgent", "RunnerError", "compose_prompt"]

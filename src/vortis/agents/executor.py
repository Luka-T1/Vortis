"""AgentExecutor — runs a single agent tick."""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import TYPE_CHECKING, Any

from vortis.agents._stubs import AgentResult
from vortis.agents.errors import (
    AgentTickError,
    EscalateError,
    FatalError,
    classify_error,
    retry_delay,
)
from vortis.agents.tool_resolver import resolve_agent_tools
from vortis.core.events import EventBus, EventType

if TYPE_CHECKING:
    from vortis.agents.manager import AgentManager

logger = logging.getLogger(__name__)

_MAX_RETRIES = 3

_AGENT_TICK_DEFAULT_MODEL = "gemma4:31b"


def _should_retry_empty_result(result: AgentResult) -> bool:
    """Retry only a genuinely empty turn with no completed tool effects."""

    return not (result.content or "").strip() and not result.tool_results


def _resolve_tick_model(config: dict[str, Any], system: Any) -> str:
    """Resolve a managed tick model without hiding the system default."""

    return (
        config.get("model")
        or (getattr(system, "model", "") if system is not None else "")
        or _AGENT_TICK_DEFAULT_MODEL
    )


def _available_tick_models(engine: Any, resolved_model: str) -> list[str]:
    """Return every model the active engine can actually route to.

    Keep the resolved default first when the engine confirms it is available,
    preserving the existing fallback behavior. Some remote engines cannot list
    models, so retain the resolved model as a last-resort singleton when model
    discovery fails or returns no usable identifiers.
    """

    try:
        listed = engine.list_models()
    except Exception as exc:
        logger.warning("Could not list models for managed-agent routing: %s", exc)
        return [resolved_model] if resolved_model else []

    candidates = [listed] if isinstance(listed, str) else listed or []
    available: list[str] = []
    for candidate in candidates:
        normalized = candidate.strip() if isinstance(candidate, str) else ""
        if normalized and normalized not in available:
            available.append(normalized)

    if not available:
        return [resolved_model] if resolved_model else []
    if resolved_model in available:
        available.remove(resolved_model)
        available.insert(0, resolved_model)
    return available


def _tool_calls_for_storage(result: AgentResult) -> list[dict[str, Any]] | None:
    """Convert executor tool results to the managed-message storage contract."""

    calls: list[dict[str, Any]] = []
    for tool_result in result.tool_results:
        metadata = getattr(tool_result, "metadata", {}) or {}
        arguments = metadata.get("arguments", "")
        if not isinstance(arguments, str):
            try:
                arguments = json.dumps(arguments, sort_keys=True)
            except (TypeError, ValueError):
                arguments = json.dumps(str(arguments))
        calls.append(
            {
                "tool": getattr(tool_result, "tool_name", ""),
                "arguments": arguments,
                "result": getattr(tool_result, "content", "") or "",
                "success": bool(getattr(tool_result, "success", False)),
                "latency": float(getattr(tool_result, "latency_seconds", 0.0) or 0.0)
                * 1000.0,
            }
        )
    return calls or None


class AgentExecutor:
    """Executes a single tick for a managed agent.

    Constructor receives a JarvisSystem reference for access to engine,
    tools, config, memory backends, and all other primitives.
    """

    def __init__(
        self,
        manager: AgentManager,
        event_bus: EventBus,
        system: Any = None,
        trace_store: Any = None,
    ) -> None:
        self._system = system
        self._manager = manager
        self._bus = event_bus
        self._trace_store = trace_store
        self._toolkit_local = threading.local()

    def set_system(self, system: Any) -> None:
        """Deferred system injection — called after JarvisSystem is constructed."""
        self._system = system

    def _set_activity(self, agent_id: str, activity: str) -> None:
        """Update the agent's current_activity for progress visibility."""
        try:
            self._manager.update_agent(agent_id, current_activity=activity)
        except Exception:
            pass

    def run_ephemeral(
        self,
        agent_type: str,
        system_prompt: str,
        input_text: str,
        tools: list[str] | None = None,
    ) -> Any:
        """Run a one-shot agent turn with no lifecycle tracking."""
        from vortis.core.registry import AgentRegistry

        agent_cls = AgentRegistry.get(agent_type)
        engine = (
            getattr(self._system, "engine", None)
            if self._system is not None
            else getattr(self._manager, "_engine", None)
        )
        if not tools:
            agent = agent_cls(
                engine=engine,
                system_prompt=system_prompt,
                bus=self._bus,
            )
            return agent.run(input_text)

        import vortis.tools  # noqa: F401
        from vortis.agents.orchestrator import OrchestratorAgent
        from vortis.core.registry import ToolRegistry
        from vortis.tools._stubs import BaseTool

        instances = []
        for name in tools:
            if not ToolRegistry.contains(name):
                continue
            registered = ToolRegistry.get(name)
            if isinstance(registered, BaseTool):
                instances.append(registered)
            elif isinstance(registered, type) and issubclass(registered, BaseTool):
                from vortis.tools._paths import file_tool_kwargs

                instances.append(
                    registered(
                        **file_tool_kwargs(name, getattr(self._system, "config", None))
                    )
                )

        execution_cls = (
            agent_cls
            if getattr(agent_cls, "accepts_tools", False)
            else OrchestratorAgent
        )
        system = self._system
        agent = execution_cls(
            engine=engine,
            model=getattr(system, "model", "") or _AGENT_TICK_DEFAULT_MODEL,
            system_prompt=system_prompt,
            tools=instances,
            bus=self._bus,
            capability_policy=getattr(system, "capability_policy", None),
            rate_limiter=getattr(system, "rate_limiter", None),
            agent_id=f"ephemeral:{agent_type}",
        )
        return agent.run(input_text)

    def execute_tick(self, agent_id: str, *, lock_already_held: bool = False) -> None:
        """Run one tick for the given agent.

        1. Acquire concurrency guard (start_tick)
        2. Invoke agent with retry logic
        3. Update stats
        4. Release guard (end_tick)

        ``lock_already_held`` is set by callers that took the start_tick()
        lock themselves before spawning the worker (e.g. the HTTP /run route
        guards against concurrent POSTs by acquiring before threading).
        Without this flag, the executor would re-acquire and trip its own
        guard — bailing out with no end_tick(), leaving the agent stuck in
        ``status='running'`` forever.
        """
        if lock_already_held:
            self._set_activity(agent_id, "Preparing tick...")
        else:
            try:
                self._manager.start_tick(agent_id)
                self._set_activity(agent_id, "Preparing tick...")
            except ValueError:
                logger.warning("Agent %s already running, skipping tick", agent_id)
                return

        agent = self._manager.get_agent(agent_id)
        if agent is None:
            logger.error("Agent %s not found", agent_id)
            return

        self._bus.publish(
            EventType.AGENT_TICK_START,
            {
                "agent_id": agent_id,
                "agent_name": agent["name"],
            },
        )

        def _on_activity(event: Any) -> None:
            if event.data.get("agent") == agent_id:
                self._manager.update_agent(agent_id, last_activity_at=time.time())

        self._bus.subscribe(EventType.TOOL_CALL_START, _on_activity)
        self._bus.subscribe(EventType.INFERENCE_START, _on_activity)

        trace_steps: list[dict[str, Any]] = []

        def _on_tool_start(event: Any) -> None:
            if event.data.get("agent") == agent_id:
                trace_steps.append(
                    {
                        "type": "tool_call",
                        "input": {
                            "tool": event.data.get("tool"),
                            "args": event.data.get("args"),
                        },
                        "start_time": event.timestamp,
                    }
                )

        def _on_tool_end(event: Any) -> None:
            if event.data.get("agent") == agent_id and trace_steps:
                for step in reversed(trace_steps):
                    if step["type"] == "tool_call" and "output" not in step:
                        step["output"] = {
                            "result": str(event.data.get("result", ""))[:4096],
                        }
                        step["duration"] = event.data.get("duration", 0)
                        break

        if self._trace_store:
            self._bus.subscribe(EventType.TOOL_CALL_START, _on_tool_start)
            self._bus.subscribe(EventType.TOOL_CALL_END, _on_tool_end)

        tick_start = time.time()
        tick_clock = time.perf_counter()
        result = None
        error_info = None

        try:
            result = self._run_with_retries(agent)
        except AgentTickError as e:
            error_info = e
        finally:
            self._bus.unsubscribe(EventType.TOOL_CALL_START, _on_activity)
            self._bus.unsubscribe(EventType.INFERENCE_START, _on_activity)

            if self._trace_store:
                self._bus.unsubscribe(EventType.TOOL_CALL_START, _on_tool_start)
                self._bus.unsubscribe(EventType.TOOL_CALL_END, _on_tool_end)

            tick_duration = time.perf_counter() - tick_clock
            self._finalize_tick(agent_id, result, error_info, tick_duration)

            if self._trace_store:
                self._save_trace(
                    agent_id,
                    agent,
                    result,
                    error_info,
                    tick_start,
                    tick_duration,
                    trace_steps,
                )

    def _run_with_retries(self, agent: dict) -> AgentResult:
        """Invoke the agent, retrying on RetryableError up to _MAX_RETRIES."""
        last_error: AgentTickError | None = None

        for attempt in range(_MAX_RETRIES):
            try:
                return self._invoke_agent(agent)
            except AgentTickError as e:
                if not e.retryable or attempt == _MAX_RETRIES - 1:
                    raise
                last_error = e
                delay = retry_delay(attempt)
                logger.info(
                    "Agent %s tick retry %d/%d in %ds: %s",
                    agent["id"],
                    attempt + 1,
                    _MAX_RETRIES,
                    delay,
                    e,
                )
                time.sleep(delay)
            except Exception as e:
                classified = classify_error(e)
                if not classified.retryable or attempt == _MAX_RETRIES - 1:
                    raise classified from e
                delay = retry_delay(attempt)
                logger.info(
                    "Agent %s tick retry %d/%d in %ds: %s",
                    agent["id"],
                    attempt + 1,
                    _MAX_RETRIES,
                    delay,
                    e,
                )
                time.sleep(delay)

        raise last_error or FatalError("max retries exhausted")

    def _invoke_agent(self, agent: dict) -> AgentResult:
        """Invoke one agent while owning every resource its resolver opens."""

        previous = getattr(self._toolkit_local, "current", None)
        self._toolkit_local.current = None
        try:
            return self._invoke_agent_impl(agent)
        finally:
            current = getattr(self._toolkit_local, "current", None)
            if current is not None:
                current.close()
            self._toolkit_local.current = previous

    def _invoke_agent_impl(self, agent: dict) -> AgentResult:
        """Implementation split out so the wrapper owns resolver lifetime."""
        from vortis.agents import AgentRegistry

        agent_type = agent.get("agent_type", "monitor_operative")
        agent_cls = AgentRegistry.get(agent_type)
        if agent_cls is None:
            raise FatalError(f"Unknown agent type: {agent_type}")

        config = agent.get("config", {})
        agent_accepts_tools = bool(getattr(agent_cls, "accepts_tools", False))
        supports_tool_fallback = bool(
            getattr(agent_cls, "supports_managed_tool_fallback", False)
        )

        engine = self._system.engine if self._system else None
        if engine is None:
            raise FatalError("No engine available in JarvisSystem")
        model = _resolve_tick_model(config, self._system)
        if not model:
            raise FatalError("No model configured for agent")

        logger.info(
            "Agent %s [%s]: using model=%s, engine=%s",
            agent["name"],
            agent["id"],
            model,
            type(engine).__name__,
        )
        self._set_activity(agent["id"], f"Loading model {model}...")

        router_policy_key = config.get("router_policy")
        if router_policy_key and self._system:
            try:
                from vortis.core.registry import RouterPolicyRegistry
                from vortis.learning.routing.router import (
                    build_routing_context,
                )

                policy = RouterPolicyRegistry.create(
                    router_policy_key,
                    available_models=_available_tick_models(engine, model),
                )
                instruction = config.get("instruction", "")
                ctx = build_routing_context(instruction)
                selected = policy.select_model(ctx)
                if selected:
                    model = selected
            except Exception:
                pass

        mcp_tools: list[Any] = []
        mcp_clients: list[Any] = []
        if (
            config.get("mcp_tools", True) is not False
            and self._system is not None
            and (agent_accepts_tools or supports_tool_fallback)
        ):
            provider = getattr(
                self._system,
                "get_managed_agent_mcp_tools",
                None,
            )
            if callable(provider):
                try:
                    mcp_tools, mcp_clients = provider()
                except Exception as exc:
                    logger.warning("Managed-agent MCP discovery failed: %s", exc)
            else:
                mcp_tools = list(getattr(self._system, "mcp_tools", []) or [])
                mcp_clients = list(getattr(self._system, "_mcp_clients", []) or [])

            if not mcp_tools:
                try:
                    from vortis.tools.mcp_adapter import MCPToolAdapter

                    pool = (
                        getattr(
                            getattr(self._system, "tool_executor", None),
                            "_tools",
                            {},
                        )
                        or {}
                    )
                    mcp_tools = [
                        tool
                        for tool in pool.values()
                        if isinstance(tool, MCPToolAdapter)
                    ]
                except Exception:
                    mcp_tools = []

        resolved_toolkit = resolve_agent_tools(
            agent,
            engine=engine,
            model=model,
            memory_backend=getattr(self._system, "memory_backend", None),
            channel_backend=getattr(self._system, "channel_backend", None),
            mcp_tools=mcp_tools,
            mcp_clients=mcp_clients,
            knowledge_db_path=getattr(self._system, "knowledge_db_path", None),
            app_config=getattr(self._system, "config", None),
        )
        self._toolkit_local.current = resolved_toolkit
        tool_instances = resolved_toolkit.instances
        logger.info(
            "Agent %s: resolved %d tools (%s)",
            agent["name"],
            len(tool_instances),
            ", ".join(resolved_toolkit.by_name) or "none",
        )

        execution_agent_cls = agent_cls
        if tool_instances and not agent_accepts_tools and supports_tool_fallback:
            from vortis.agents.orchestrator import OrchestratorAgent

            execution_agent_cls = OrchestratorAgent
            logger.info(
                "Agent %s: %s does not accept tools; using %s for this "
                "tool-enabled tick",
                agent["name"],
                agent_cls.__name__,
                execution_agent_cls.__name__,
            )

        agent_kwargs: dict[str, Any] = {}
        sys_prompt = config.get("system_prompt")
        if getattr(execution_agent_cls, "accepts_tools", False) and tool_instances:
            agent_kwargs["tools"] = tool_instances
        if self._bus is not None:
            agent_kwargs["bus"] = self._bus
        if self._system is not None:
            cap_policy = getattr(self._system, "capability_policy", None)
            if cap_policy is not None:
                agent_kwargs["capability_policy"] = cap_policy
            rate_limiter = getattr(self._system, "rate_limiter", None)
            if rate_limiter is not None:
                agent_kwargs["rate_limiter"] = rate_limiter
        agent_kwargs["agent_id"] = agent["id"]
        if getattr(self, "_confirm_callback", None) is not None:
            agent_kwargs["interactive"] = True
            agent_kwargs["confirm_callback"] = self._confirm_callback

        import inspect

        init_sig = inspect.signature(execution_agent_cls.__init__)
        accepts_var_kw = any(
            p.kind == inspect.Parameter.VAR_KEYWORD
            for p in init_sig.parameters.values()
        )

        def _accepts(name: str) -> bool:
            return accepts_var_kw or name in init_sig.parameters

        if sys_prompt is not None and _accepts("system_prompt"):
            agent_kwargs["system_prompt"] = sys_prompt
        agent_kwargs = {
            name: value for name, value in agent_kwargs.items() if _accepts(name)
        }

        state_kwargs: dict[str, Any] = {}
        if _accepts("operator_id"):
            state_kwargs["operator_id"] = agent["id"]
        if self._system is not None:
            if _accepts("session_store"):
                state_kwargs["session_store"] = getattr(
                    self._system, "session_store", None
                )
            if _accepts("memory_backend"):
                state_kwargs["memory_backend"] = getattr(
                    self._system, "memory_backend", None
                )
            cfg = getattr(self._system, "config", None)
            if _accepts("prompt_builder") and (
                cfg is not None or sys_prompt is not None
            ):
                from vortis.prompt.builder import SystemPromptBuilder

                state_kwargs["prompt_builder"] = SystemPromptBuilder(
                    agent_template=(
                        sys_prompt
                        if sys_prompt is not None
                        else getattr(
                            getattr(cfg, "agent", None),
                            "default_system_prompt",
                            "",
                        )
                        or ""
                    ),
                    memory_files_config=getattr(cfg, "memory_files", None),
                    system_prompt_config=getattr(cfg, "system_prompt", None),
                )

        try:
            try:
                agent_instance = execution_agent_cls(
                    engine,
                    model,
                    **agent_kwargs,
                    **state_kwargs,
                )
            except TypeError:
                try:
                    agent_instance = execution_agent_cls(
                        engine,
                        model,
                        **agent_kwargs,
                    )
                except TypeError:
                    agent_instance = execution_agent_cls(engine, model)
        except Exception:
            resolved_toolkit.close()
            raise

        if resolved_toolkit.mcp_clients:
            agent_instance._mcp_clients = resolved_toolkit.mcp_clients

        from vortis.security.runtime import wire_agent_security

        wire_agent_security(
            agent_instance,
            bus=self._bus,
            capability_policy=getattr(self._system, "capability_policy", None),
            rate_limiter=getattr(self._system, "rate_limiter", None),
            agent_id=agent["id"],
        )

        logger.info(
            "Agent %s: tool wiring — %d tools resolved (%s), agent class %s",
            agent["name"],
            len(tool_instances),
            ", ".join(t.spec.name for t in tool_instances) or "none",
            execution_agent_cls.__name__,
        )

        import datetime
        import re

        today = datetime.date.today().strftime("%A, %B %d, %Y")
        instruction = config.get("instruction", "")
        memory = (agent.get("summary_memory") or "").strip()
        last_run_at = agent.get("last_run_at")

        tick_note = ""
        if memory:
            first_sentence = re.split(r"(?<=[.!?])\s+", memory, maxsplit=1)[0]
            first_sentence = first_sentence.strip()[:200]
            if last_run_at:
                ts = datetime.datetime.fromtimestamp(last_run_at).strftime(
                    "%Y-%m-%d %H:%M"
                )
                tick_note = f"Last tick at {ts}: {first_sentence}"
            else:
                tick_note = f"Previous tick: {first_sentence}"

        if instruction:
            input_text = f"Current date: {today}\n\nStanding instruction: {instruction}"
            if tick_note:
                input_text += f"\n\n{tick_note}"
        else:
            base = tick_note or "Continue your assigned task."
            input_text = f"Current date: {today}\n\n{base}"
        pending = self._manager.get_pending_messages(agent["id"])
        if pending:
            user_msgs = "\n".join(f"User: {m['content']}" for m in pending)
            input_text = f"{input_text}\n\nNew instructions:\n{user_msgs}"
            for m in pending:
                self._manager.mark_message_delivered(m["id"])
            logger.info(
                "Agent %s: delivering %d pending message(s)",
                agent["name"],
                len(pending),
            )
            self._set_activity(
                agent["id"],
                f"Delivering {len(pending)} message(s)...",
            )
        else:
            logger.info(
                "Agent %s: no pending messages, running with instruction only",
                agent["name"],
            )

        from vortis.agents._stubs import AgentContext

        agent_ctx = AgentContext()
        memory_results = []

        if (
            self._system
            and getattr(self._system, "memory_backend", None)
            and getattr(self._system, "config", None)
            and self._system.config.agent.context_from_memory
        ):
            try:
                from vortis.tools.storage.context import (
                    ContextConfig,
                    format_context,
                )

                sys_cfg = self._system.config
                ctx_cfg = ContextConfig(
                    top_k=sys_cfg.memory.context_top_k,
                    min_score=sys_cfg.memory.context_min_score,
                    max_context_tokens=sys_cfg.memory.context_max_tokens,
                )
                query = ""
                if pending:
                    query = " ".join(m["content"] for m in pending)
                elif instruction:
                    query = instruction

                if query:
                    results = self._system.memory_backend.retrieve(
                        query,
                        top_k=ctx_cfg.top_k,
                    )
                    memory_results = [
                        r for r in results if r.score >= ctx_cfg.min_score
                    ]
                    if memory_results:
                        retrieved = format_context(memory_results)
                        input_text = (
                            f"Retrieved context from knowledge base:\n"
                            f"{retrieved}\n\n{input_text}"
                        )
            except Exception:
                pass

        agent_ctx.memory_results = memory_results
        self._set_activity(agent["id"], "Generating response...")
        logger.info(
            "Agent %s: calling agent.run() with %d chars input",
            agent["name"],
            len(input_text),
        )
        _t0 = time.perf_counter()
        try:
            result = agent_instance.run(input_text, context=agent_ctx)

            if _should_retry_empty_result(result):
                self._set_activity(
                    agent["id"],
                    "Retrying (empty response)...",
                )
                logger.warning(
                    "Agent %s: empty content, retrying once",
                    agent["name"],
                )
                result = agent_instance.run(input_text, context=agent_ctx)
        finally:
            resolved_toolkit.close()

        _elapsed = time.perf_counter() - _t0
        logger.info(
            "Agent %s: agent.run() completed in %.1fs, "
            "content_len=%d, turns=%d, tokens=%s",
            agent["name"],
            _elapsed,
            len(result.content or ""),
            result.turns,
            result.metadata.get("total_tokens", "?"),
        )
        return result

    def _build_error_detail(self, error: AgentTickError) -> dict[str, Any]:
        """Build structured error detail for trace metadata."""
        import traceback

        from vortis.agents.errors import (
            EscalateError,
            FatalError,
            suggest_action,
        )

        if isinstance(error, EscalateError):
            error_type = "escalate"
        elif isinstance(error, FatalError):
            error_type = "fatal"
        else:
            error_type = "retryable"

        return {
            "error_type": error_type,
            "error_message": str(error)[:2000],
            "suggested_action": suggest_action(error),
            "stack_trace_summary": "".join(
                traceback.format_exception(type(error), error, error.__traceback__)[-3:]
            )[:1000]
            if error.__traceback__
            else "",
        }

    def _finalize_tick(
        self,
        agent_id: str,
        result: AgentResult | None,
        error: AgentTickError | None,
        duration: float,
    ) -> None:
        """Update agent state after tick completion or failure."""
        self._set_activity(agent_id, "Finalizing...")
        if error is None:
            logger.info(
                "Tick succeeded for agent %s in %.1fs, response_len=%d",
                agent_id,
                duration,
                len(result.content or "") if result else 0,
            )
            self._manager.end_tick(agent_id)
            self._manager.update_agent(agent_id, total_runs_increment=1)

            if result:
                tokens = (
                    result.metadata.get("total_tokens")
                    or result.metadata.get("tokens_used")
                    or 0
                )
                in_tokens = result.metadata.get("prompt_tokens", 0)
                out_tokens = result.metadata.get(
                    "completion_tokens",
                    0,
                )
                cost = result.metadata.get("cost", 0.0)
                budget_kwargs: dict[str, Any] = {"stall_retries": 0}
                if tokens > 0:
                    budget_kwargs["total_tokens_increment"] = tokens
                if in_tokens > 0:
                    budget_kwargs["input_tokens_increment"] = in_tokens
                if out_tokens > 0:
                    budget_kwargs["output_tokens_increment"] = out_tokens
                if cost > 0:
                    budget_kwargs["total_cost_increment"] = cost
                self._manager.update_agent(agent_id, **budget_kwargs)

                self._manager.update_summary_memory(agent_id, result.content)
                self._manager.store_agent_response(
                    agent_id,
                    result.content,
                    tool_calls=_tool_calls_for_storage(result),
                )

            agent_data = self._manager.get_agent(agent_id)
            if agent_data:
                config = agent_data.get("config", {})
                max_cost = config.get("max_cost", 0)
                max_tokens = config.get("max_total_tokens", 0)
                exceeded = False
                if max_cost > 0 and agent_data["total_cost"] > max_cost:
                    exceeded = True
                if max_tokens > 0 and agent_data["total_tokens"] > max_tokens:
                    exceeded = True
                if exceeded:
                    self._manager.update_agent(agent_id, status="budget_exceeded")
                    self._bus.publish(
                        EventType.AGENT_BUDGET_EXCEEDED,
                        {
                            "agent_id": agent_id,
                            "total_cost": agent_data["total_cost"],
                            "total_tokens": agent_data["total_tokens"],
                            "max_cost": max_cost,
                            "max_tokens": max_tokens,
                        },
                    )
            self._bus.publish(
                EventType.AGENT_TICK_END,
                {
                    "agent_id": agent_id,
                    "duration": duration,
                    "status": "ok",
                },
            )
        elif isinstance(error, EscalateError):
            logger.warning(
                "Tick escalated for agent %s after %.1fs: %s",
                agent_id,
                duration,
                error,
            )
            self._manager.end_tick(agent_id)
            self._manager.update_agent(agent_id, status="needs_attention")
            self._bus.publish(
                EventType.AGENT_TICK_ERROR,
                {
                    "agent_id": agent_id,
                    "error": str(error),
                    "error_type": "escalate",
                    "duration": duration,
                },
            )
        else:
            logger.error(
                "Tick failed for agent %s after %.1fs: %s",
                agent_id,
                duration,
                error,
                exc_info=error,
            )
            self._manager.end_tick(agent_id)
            self._manager.update_agent(agent_id, status="error")
            error_msg = str(error)[:2000]
            self._manager.update_summary_memory(agent_id, f"ERROR: {error_msg}")
            self._bus.publish(
                EventType.AGENT_TICK_ERROR,
                {
                    "agent_id": agent_id,
                    "error": str(error),
                    "error_type": (
                        "fatal"
                        if isinstance(error, FatalError)
                        else "retryable_exhausted"
                    ),
                    "duration": duration,
                },
            )

    def _save_trace(
        self,
        agent_id: str,
        agent: dict,
        result: AgentResult | None,
        error: AgentTickError | None,
        tick_start: float,
        tick_duration: float,
        trace_steps: list[dict[str, Any]],
    ) -> None:
        """Persist an execution trace to the trace store."""
        from vortis.core.types import StepType, Trace, TraceStep

        steps = []
        for s in trace_steps:
            steps.append(
                TraceStep(
                    step_type=(
                        StepType.TOOL_CALL
                        if s["type"] == "tool_call"
                        else StepType.GENERATE
                    ),
                    input=s.get("input", {}),
                    output=s.get("output", {}),
                    duration_seconds=s.get("duration", 0),
                    timestamp=s.get("start_time", tick_start),
                )
            )

        metadata: dict[str, Any] = {}
        if error is not None:
            metadata["error_detail"] = self._build_error_detail(error)

        outcome = "success" if error is None else "error"
        trace = Trace(
            agent=agent_id,
            query=agent.get("summary_memory", "")[:200],
            result=result.content[:200] if result else "",
            model=agent.get("config", {}).get("model", ""),
            outcome=outcome,
            steps=steps,
            started_at=tick_start,
            ended_at=tick_start + tick_duration,
            total_latency_seconds=tick_duration,
            metadata=metadata,
        )
        try:
            self._trace_store.save(trace)
        except Exception:
            logger.warning(
                "Failed to save trace for agent %s",
                agent_id,
                exc_info=True,
            )

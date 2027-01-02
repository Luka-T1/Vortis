"""core/tasks/brain.py — one round of a tool-calling model.

The engine drives the loop; this answers one question: given the conversation
so far and the tools on offer, what does the model say or call next?

It walks the same Gemini ladder and cooldowns as core/gemini.py, with one
difference. gemini.call() leads with a Live rung and can fall to a provider
through a path that passes no tools — right for one-shot calls, wrong here,
where a turn landing on either would come back as prose describing a call.
So this uses the ladder's REST models, and makes the configured provider a
real tool-calling rung.

Turns are stored vendor-neutral, so a task that began on Gemini can continue on
a fallback provider, and survives a restart:

    {"role": "user",  "text"}
    {"role": "model", "text", "calls": [{id, name, args, sig}]}
    {"role": "tool",  "results": [{id, name, result}]}

Gemini 3 attaches a thought signature to every function call and rejects the
next request without it, so signatures are kept with the history; a model that
rejects another model's signatures after a fallback is asked again without them.
"""
from __future__ import annotations

import base64
import json
import time


class NoModel(RuntimeError):
    """Nothing answered. `transient` means waiting is likely to help: quota,
    an overloaded model, a dropped connection — as opposed to no key at all."""

    def __init__(self, message: str, transient: bool):
        super().__init__(message)
        self.transient = transient


_NETWORK_HINTS = ("connecterror", "connection", "timed out", "timeout", "getaddrinfo",
                  "temporarily", "network", "unreachable", "reset by peer")


def _is_network(msg: str) -> bool:
    low = msg.lower()
    return any(h in low for h in _NETWORK_HINTS)


def to_gemini(turns: list, signatures: bool = True) -> list:
    from google.genai import types

    out = []
    for t in turns:
        if t["role"] == "user":
            out.append(types.Content(role="user", parts=[types.Part(text=t.get("text") or "")]))
        elif t["role"] == "model":
            parts = [types.Part(text=t["text"])] if t.get("text") else []
            for n, c in enumerate(t.get("calls") or []):
                kw = {"function_call": types.FunctionCall(name=c["name"], args=c.get("args") or {})}
                if signatures and c.get("sig"):
                    kw["thought_signature"] = base64.b64decode(c["sig"])
                elif n == 0:
                    kw["thought_signature"] = b"skip_thought_signature_validator"
                parts.append(types.Part(**kw))
            if parts:
                out.append(types.Content(role="model", parts=parts))
        elif t["role"] == "tool":
            out.append(types.Content(role="user", parts=[
                types.Part.from_function_response(name=r["name"], response={"result": r["result"]})
                for r in t["results"]]))
    return out


def to_openai(turns: list, system: str) -> list:
    msgs = [{"role": "system", "content": system}]
    for t in turns:
        if t["role"] == "user":
            msgs.append({"role": "user", "content": t.get("text") or ""})
        elif t["role"] == "model":
            m = {"role": "assistant", "content": t.get("text") or None}
            if t.get("calls"):
                m["tool_calls"] = [{"id": c["id"], "type": "function", "function": {
                    "name": c["name"], "arguments": json.dumps(c.get("args") or {})}}
                    for c in t["calls"]]
            msgs.append(m)
        elif t["role"] == "tool":
            msgs += [{"role": "tool", "tool_call_id": r["id"], "name": r["name"],
                      "content": str(r["result"])} for r in t["results"]]
    return msgs


def _ask_gemini(model: str, system: str, turns: list, decls, timeout_ms: int = 40_000) -> dict:
    from google.genai import types

    from core import gemini, latency, model_health

    cfg = {"system_instruction": system,
           "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True)}
    if decls:
        cfg["tools"] = [{"function_declarations": decls}]
    client = gemini.client(timeout_ms=timeout_ms)
    started = time.monotonic()
    try:
        try:
            resp = client.models.generate_content(model=model, contents=to_gemini(turns),
                                                  config=types.GenerateContentConfig(**cfg))
        except Exception as e:
            if "signature" not in str(e).lower():
                raise
            resp = client.models.generate_content(model=model, contents=to_gemini(turns, signatures=False),
                                                  config=types.GenerateContentConfig(**cfg))
    except Exception:
        latency.record("model", model, started, ok=False)
        raise
    latency.record("model", model, started)
    model_health.answered(model)
    cand = (resp.candidates or [None])[0]
    text, calls = [], []
    for part in (getattr(getattr(cand, "content", None), "parts", None) or []):
        if getattr(part, "thought", False):
            continue
        fc = getattr(part, "function_call", None)
        if fc is not None and fc.name:
            sig = getattr(part, "thought_signature", None)
            calls.append({"id": fc.id or f"call_{len(calls)}_{int(time.time() * 1000)}",
                          "name": fc.name, "args": dict(fc.args or {}),
                          "sig": base64.b64encode(sig).decode("ascii") if sig else ""})
        elif getattr(part, "text", None):
            text.append(part.text)
    if not text and not calls:
        raise RuntimeError(f"empty answer ({getattr(cand, 'finish_reason', 'no candidate')})")
    return {"text": "".join(text).strip(), "calls": calls}


def _ask_provider(model: str, system: str, turns: list, decls) -> dict:
    from core import gemini, latency
    from memory.config_manager import get_provider_config
    from providers import registry, schema

    pid = model[len(gemini.PROVIDER_PREFIX):]
    llm = registry.build(pid, get_provider_config(pid))
    text, calls = llm.complete(to_openai(turns, system),
                               tools=schema.to_openai(decls) if decls else None, timeout=120)
    return {"text": (text or "").strip(),
            "calls": [{"id": c.id or f"call_{i}", "name": c.name, "args": dict(c.args or {}), "sig": ""}
                      for i, c in enumerate(calls or [])]}


HEDGE_S = 4.0
HEDGE_HARD_S = 12.0
WALK_BUDGET_S = 45.0
SLOW_RUNG_S = 8.0


def quick(model: str) -> bool:
    return "lite" in model


def race(system: str, turns: list, decls: list | None, budget: float | None = None,
         head_start: float = HEDGE_S) -> dict:
    """The strong models first; if they are slow, the quick ones join in and the first good answer wins."""
    import queue
    import threading

    budget = budget or WALK_BUDGET_S
    began = time.monotonic()
    done: queue.Queue = queue.Queue()

    def start(want) -> None:
        def work() -> None:
            try:
                left = budget - (time.monotonic() - began)
                done.put(ask(system, turns, decls, providers=False, alone=False, budget=left, want=want))
            except Exception as e:
                done.put(e)
        threading.Thread(target=work, name="model-race", daemon=True).start()

    start(lambda m: not quick(m))
    errors, running, joined = [], 1, False
    while running or not joined:
        left = budget - (time.monotonic() - began)
        try:
            got = done.get(timeout=max(0.05, left + 1.0 if joined else min(head_start, left)))
        except queue.Empty:
            if joined:
                errors.append(NoModel("the time for this answer is spent", transient=True))
                break
            got = None
        if isinstance(got, dict):
            return got
        if got is not None:
            errors.append(got)
            running -= 1
        if not joined:
            joined = True
            running += 1
            start(quick)
    raise NoModel("; ".join(str(e)[:160] for e in errors),
                  transient=any(getattr(e, "transient", False) for e in errors))


def ask(system: str, turns: list, decls: list | None, providers: bool = True, alone: bool = True,
        budget: float | None = None, want=None) -> dict:
    """One model turn: {"text": str, "calls": [...]}. Raises NoModel."""
    from contextlib import nullcontext

    from core import gemini, model_health, models
    from core.action_loader import strip_meta

    decls = strip_meta(decls) if decls else None
    rungs: list = []
    if gemini.api_key():
        ladder = [m for m in gemini._LADDERS[gemini.SMART]
                  if m != gemini.LIVE and not m.startswith(gemini.PROVIDER_PREFIX) and (want is None or want(m))]
        if gemini.all_resting(ladder):
            if not alone:
                raise NoModel("every Gemini model is resting after a 429 quota error", transient=True)
        else:
            rungs = model_health.arrange(gemini.usable_rungs(ladder))
    provider = list(gemini._provider_rungs(gemini.SMART)) if providers else []
    rungs = rungs + provider
    if not rungs and not alone:
        raise NoModel("no Gemini key and no provider configured", transient=False)

    errors, transient = [], False
    began = time.monotonic()
    slow = False
    pending = list(rungs)
    while pending:
        model = pending.pop(0)
        spent = time.monotonic() - began
        left = min(WALK_BUDGET_S, budget or WALK_BUDGET_S) - spent
        if budget is not None and budget - spent <= 1.0:
            errors.append(f"{model}: skipped, the time for this answer is spent")
            transient = True
            continue
        if slow and left <= 1.0 and not model.startswith(gemini.PROVIDER_PREFIX):
            errors.append(f"{model}: skipped, the walk spent its budget")
            continue
        timeout_ms = int(min(SLOW_RUNG_S, left) * 1000) if slow or model_health.doubtful(model) else 40_000
        if budget is not None:
            timeout_ms = min(timeout_ms, int((budget - spent) * 1000))
        try:
            if model.startswith(gemini.PROVIDER_PREFIX):
                return _ask_provider(model, system, turns, decls)
            with models.TRACKER.run("gemini", model, "task") if alone else nullcontext():
                return _ask_gemini(model, system, turns, decls, timeout_ms)
        except Exception as e:
            msg = str(e)
            errors.append(f"{model}: {msg[:120]}")
            if gemini.is_quota_error(msg):
                gemini._cool(model, gemini.quota_rest(msg))
                transient = True
            elif gemini.is_gone_error(msg):
                gemini._cool(model, gemini._GONE_SECONDS)
            elif gemini.is_unavailable_error(msg):
                gemini.rest_unavailable(model)
                transient = True
                slow = True
            elif _is_network(msg):
                transient = True
                slow = True
            print(f"[Tasks] {model} failed: {msg[:160]}")
            if slow:
                pending = model_health.proven_first(pending)
    if alone:
        try:
            return models.Cascade(label="task").turn(system, turns, decls, job="task", cheap_only=True,
                                                     skip=("gemini",))
        except models.NoModel as e:
            errors.append(str(e)[:160])
            transient = transient or _is_network(str(e)) or "resting" in str(e)
    raise NoModel("no model answered — " + "; ".join(errors[-3:]), transient=transient)

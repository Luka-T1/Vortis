from __future__ import annotations

import json
import re
from typing import Callable


KEEP = {"type", "description", "properties", "required", "items", "enum"}
# English stems first; the Serbian stems (analiz, simulac, dizajn, ...) match spoken Serbian requests.
COMPLEX = re.compile(
    r"analy|optimi|simulat|design|prove|research|architecture|compare|strategy|"
    r"analiz|optimiz|simulac|projekt|dizajn|dokaz|uporedi|istra[zž]i|arhitektur",
    re.IGNORECASE,
)
PLANNER = (
    "You are the planner for a cheaper model that will do the work with tools. Write a short plan "
    "of at most eight numbered steps for the task: which tool to use at each step, what to check "
    "after it, and the one or two mistakes most likely to happen. Do not do the task and do not "
    "write the final answer. At most 180 words, in English."
)


CALC = {
    "name": "calculate",
    "description": "Evaluate an arithmetic expression exactly: + - * / ^, sin, cos, tan, exp, log, sqrt, pi. "
                   "Use it for every calculation instead of working numbers out in your head.",
    "input_schema": {"type": "object", "properties": {"expression": {"type": "string"}}, "required": ["expression"]},
}


def calculate(args: dict) -> str:
    from core import safe_expr

    try:
        return repr(safe_expr.compile_expr(str(args.get("expression") or ""), ())())
    except Exception as e:
        return f"error: {e}"


def is_complex(task: str, deep: bool = False) -> bool:
    task = str(task or "")
    return bool(deep or (len(task) > 220 and COMPLEX.search(task)) or len(COMPLEX.findall(task)) >= 3)


def _schema(s):
    if not isinstance(s, dict):
        return s
    out = {}
    for key, value in s.items():
        if key not in KEEP:
            continue
        if key == "type":
            if isinstance(value, list):
                value = next((v for v in value if v != "null"), "string")
            out[key] = str(value).upper()
        elif key == "properties":
            out[key] = {n: _schema(p) for n, p in value.items()}
        elif key == "items":
            out[key] = _schema(value)
        else:
            out[key] = value
    return out


def declarations(tools: list[dict] | None) -> list[dict]:
    """Tools in Gemini's declaration form. One declaration per name: a second
    tool of a name already given (a plugin that repeats a built-in tool) is
    left out - the APIs refuse the whole request over a duplicate, and the
    first one is the built-in (the same rule core/plugin_loader applies)."""
    out = []
    seen: set[str] = set()
    for t in tools or []:
        fn = t.get("function") if t.get("type") == "function" else t
        name = fn.get("name")
        if not name or name in seen:
            continue
        seen.add(name)
        params = _schema(fn.get("input_schema") or fn.get("parameters") or {})
        item = {"name": name, "description": fn.get("description", "")}
        if params.get("properties"):
            item["parameters"] = params
        out.append(item)
    return out


def _args(raw) -> dict:
    if isinstance(raw, dict):
        return raw
    try:
        value = json.loads(raw or "{}")
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _text(content) -> str:
    if isinstance(content, list):
        return "\n".join(str(p.get("text", "")) if isinstance(p, dict) else str(p) for p in content)
    return str(content or "")


def turns_from(messages: list[dict]) -> tuple[str, list[dict]]:
    system = "\n\n".join(_text(m.get("content")) for m in messages if m.get("role") == "system")
    turns: list[dict] = []
    open_calls: list[dict] = []
    counter = 0
    for m in messages:
        role = m.get("role")
        if role == "user":
            turns.append({"role": "user", "text": _text(m.get("content"))})
        elif role == "assistant":
            calls = []
            for c in m.get("tool_calls") or []:
                fn = c.get("function") or c
                counter += 1
                calls.append({"id": c.get("id") or f"c{counter}", "name": fn.get("name"),
                              "args": _args(fn.get("arguments", fn.get("args"))), "sig": ""})
            open_calls = list(calls)
            turns.append({"role": "model", "text": _text(m.get("content")), "calls": calls})
        elif role == "tool":
            call = open_calls.pop(0) if open_calls else {"id": m.get("tool_call_id") or "c0",
                                                         "name": m.get("name") or "tool"}
            result = {"id": call["id"], "name": m.get("name") or call["name"], "result": _text(m.get("content"))}
            if turns and turns[-1]["role"] == "tool":
                turns[-1]["results"].append(result)
            else:
                turns.append({"role": "tool", "results": [result]})
    return system, turns


class Router:
    def __init__(self, label: str = "side", claude: Callable[[], object] | None = None,
                 log: Callable[[str], None] = print, rescue: bool = False):
        from core.models import Cascade

        self.label = label
        self.log = log
        self.cascade = Cascade(claude=claude, log=log, label=label, rescue=rescue)

    def claude(self):
        return self.cascade.claude()

    def complete(self, messages: list[dict], tools: list[dict] | None = None, *, timeout: float | None = None,
                 temperature: float | None = None, model: str | None = None, effort: str | None = None,
                 session: str | None = None, level: str = "", skip: tuple[str, ...] = (), run_tool: Callable | None = None):
        from core.models import SPENT, TRACKER, cool, cooling, note_rung

        from core import usage

        strong = (str(model or "").lower() == "opus" or str(effort or "").lower() == "high") \
            and not usage.over_budget() and not cooling("claude")
        extra = {"run_tool": run_tool} if run_tool else {}
        if strong:
            try:
                with TRACKER.run("claude", str(model or ""), self.label):
                    out = self.claude().complete(messages, tools, timeout=timeout, temperature=temperature,
                                                 model=model, effort=effort, session=session, **extra)
                note_rung("claude")
                return out
            except Exception as e:
                if not SPENT.search(str(e)):
                    raise
                cool("claude", str(e))
                self.log(f"[Router] Claude is at its limit: {str(e)[:120]}")
        return self.cascade.complete(messages, tools, job=self.label, timeout=timeout, temperature=temperature,
                                     level=level, skip=skip, model=model, effort=effort, session=session, **extra)

    def cheap(self, messages: list[dict], tools: list[dict] | None = None, skip: tuple[str, ...] = ()):
        if self.cascade.rescue:
            return self.cascade.complete(messages, tools, job=self.label, skip=skip,
                                         model="sonnet", effort="medium")
        return self.cascade.complete(messages, tools, job=self.label, cheap_only=True, skip=skip)

    def think(self, system: str, question: str, rounds: int = 6) -> str:
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": question}]
        from core import models

        text, skip = "", ()
        models.note_rung("")
        for _ in range(rounds):
            text, calls = self.cheap(msgs, [CALC], skip)
            skip = () if models.last_rung() in ("", "gemini") else ("gemini",)
            if not calls:
                return text
            msgs.append({"role": "assistant", "content": text, "tool_calls": [
                {"id": c.id, "function": {"name": c.name, "arguments": json.dumps(c.args)}} for c in calls]})
            for c in calls:
                msgs.append({"role": "tool", "tool_call_id": c.id, "name": c.name, "content": calculate(c.args)})
        return text

    def plan(self, task: str) -> str:
        from core.models import HARD

        try:
            return self.cascade.text(PLANNER, task, level=HARD, job=f"{self.label} plan", timeout=120,
                                     claude_kw={"model": "sonnet", "effort": "low"})
        except Exception as e:
            self.log(f"[Router] no plan: {str(e)[:100]}")
            return ""

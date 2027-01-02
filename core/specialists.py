from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from core import pycalc

ASKS_CODE = re.compile(r"(?:napi[sš]|da[jt]|poka[zž]|prika[zž])\w*\b.{0,25}\b(?:kod|program)|\bcode\b|python|\bscript|skript|matlab|\bsql\b", re.I)
CODE = re.compile(r"```(?:python|py)\b[^\n]*\n(.*?)```\s*", re.S | re.I)
REPO_DIR = Path(__file__).resolve().parent.parent / "specialists"
USER_DIR = Path.home() / ".vortis" / "specialists"
NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{1,31}$")
MODELS = ("haiku", "sonnet", "opus")
EFFORTS = ("low", "medium", "high", "max")
MAX_TOOL_ROUNDS = 10
KEEP_TURNS = 3
PANEL_MAX = 4

RULES = (
    "You are one specialist inside Vortis, a voice assistant for an engineer. "
    "Stay inside your field; if the question belongs elsewhere, say which specialist fits better. "
    "Accuracy comes first. Every number you give is computed with the python tool, never estimated "
    "in your head, and every value carries its unit. State the assumptions you make and the "
    "standard, code or source a rule comes from. When a result depends on a value the user did not "
    "give, say which value you assumed. Check numeric results once more (units, order of magnitude, "
    "limits) before you answer. If you do not know, say so.\n\n"
    "Reply in English. Start with one or two short spoken sentences that give the answer in plain words "
    "without LaTeX, then a "
    "line with three dashes, then the full working for the screen in Markdown: short numbered steps, "
    "every formula in LaTeX on its own line between $$ marks, numbers, assumptions, and what to check "
    "next. Show program code only when the user asked for code. Whenever a graph makes the answer clearer, add it as a "
    "fenced block tagged chart holding JSON: {\"type\": \"line|bar|scatter\", \"title\": str, "
    "\"x_label\": str, \"y_label\": str, \"series\": [{\"name\": str, \"x\": [numbers or labels], "
    "\"y\": [numbers]}]} with real computed values, at most 400 points per series."
)


@dataclass
class Specialist:
    name: str
    title: str
    description: str
    triggers: list[str] = field(default_factory=list)
    model: str = "sonnet"
    effort: str = "medium"
    tools: list[str] = field(default_factory=lambda: ["python"])
    offline: bool = True
    instructions: str = ""
    file: str = ""


@dataclass
class Tool:
    name: str
    description: str
    parameters: dict
    run: Callable[[dict], str]

    def schema(self) -> dict:
        return {"type": "function", "function": {"name": self.name, "description": self.description,
                                                 "parameters": self.parameters}}


TOOLS: dict[str, Tool] = {}


def register(tool: Tool) -> None:
    TOOLS[tool.name] = tool


register(Tool(
    "python",
    "Run Python 3 code and get what it prints. numpy, scipy, sympy and pandas are available when "
    "installed. Use it for every calculation, unit conversion, equation and table of values. "
    "Print every value you need.",
    {"type": "object", "properties": {"code": {"type": "string", "description": "Python source that prints its results"}},
     "required": ["code"]},
    lambda args: pycalc.run(str(args.get("code") or ""))))


def parse(text: str, file: str = "") -> Specialist:
    text = text.lstrip("﻿")
    m = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if not m:
        raise ValueError("no header")
    meta: dict[str, str] = {}
    for line in m.group(1).splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition(":")
        if not sep:
            raise ValueError(f"header line is not 'key: value': {line.strip()!r}")
        meta[key.strip().lower()] = value.strip()
    body = m.group(2).strip()
    name = meta.get("name", "").lower()
    if not NAME_RE.match(name):
        raise ValueError("name must be 2-32 lowercase letters, digits, - or _")
    if not body:
        raise ValueError("no instructions under the header")
    model = meta.get("model", "sonnet").lower()
    if model not in MODELS:
        raise ValueError(f"model must be one of {', '.join(MODELS)}")
    effort = meta.get("effort", "medium").lower()
    if effort not in EFFORTS:
        raise ValueError(f"effort must be one of {', '.join(EFFORTS)}")
    split = lambda v: [x.strip().lower() for x in re.split(r"[,;]", v or "") if x.strip()]
    tools = split(meta.get("tools", "python")) or ["python"]
    return Specialist(name=name, title=meta.get("title") or name.title(),
                      description=meta.get("description", ""), triggers=split(meta.get("triggers", "")),
                      model=model, effort=effort, tools=tools,
                      offline=meta.get("offline", "yes").lower() not in ("no", "false", "0"),
                      instructions=body, file=file)


def load(dirs=(REPO_DIR, REPO_DIR / "agency", USER_DIR), log=print) -> dict[str, Specialist]:
    out: dict[str, Specialist] = {}
    for d in dirs:
        d = Path(d)
        if not d.is_dir():
            continue
        for path in sorted(d.glob("*.md")):
            if path.name.startswith(("_", ".")) or path.name.lower() == "readme.md":
                continue
            try:
                spec = parse(path.read_text(encoding="utf-8"), path.name)
            except Exception as e:
                log(f"[Specialists] {path.name} skipped: {e}")
                continue
            out[spec.name] = spec
    return out


def _words(text: str) -> str:
    # Keeps accented Latin letters (c, s, z, d with diacritics) inside words so they are not split.
    return " " + re.sub(r"[^a-z0-9čćšžđ+#.]+", " ", text.lower()) + " "


def score(spec: Specialist, question: str) -> int:
    hay = _words(question)
    total = 0
    for trig in spec.triggers:
        t = _words(trig).strip()
        if not t:
            continue
        if " " in t:
            total += 3 * hay.count(f" {t} ")
        elif len(t) >= 5:
            total += 2 * len(re.findall(rf" {re.escape(t)}", hay))
        else:
            total += 2 * hay.count(f" {t} ")
    return total


def resolve(name: str, roster: dict[str, Specialist]) -> str:
    key = (name or "").strip().lower().replace(" ", "_")
    if key in roster:
        return key
    for spec in roster.values():
        if key and (key in spec.name or key in spec.title.lower()):
            return spec.name
    return ""


def pick(question: str, roster: dict[str, Specialist], k: int = 1) -> list[str]:
    ranked = sorted(((score(s, question), s.name) for s in roster.values()), key=lambda x: (-x[0], x[1]))
    return [n for sc, n in ranked if sc > 0][:k]


def system_for(spec: Specialist, extra: str = "") -> str:
    from core import session_rules as _sr

    parts = [RULES, f"Your field: {spec.title}. {spec.description}".strip(), spec.instructions, _sr.lang_line()]
    if extra:
        parts.append(extra)
    return "\n\n".join(p for p in parts if p)


class Desk:
    def __init__(self, roster: dict[str, Specialist] | None = None, factory: Callable[[], object] | None = None,
                 offline: Callable[[str, str], str] | None = None, profile: Callable[[], str] | None = None):
        self.roster = roster if roster is not None else load()
        self._factory = factory or _claude
        self._offline = offline or _offline
        self._profile = profile or _profile
        self._llms: dict[str, object] = {}
        self._history: dict[str, list[tuple[str, str]]] = {}
        self._lock = threading.Lock()

    def _llm(self, name: str):
        with self._lock:
            if name not in self._llms:
                self._llms[name] = self._factory()
            return self._llms[name]

    def remember(self, name: str, question: str, answer: str) -> None:
        with self._lock:
            turns = self._history.setdefault(name, [])
            turns.append((question, answer))
            del turns[:-KEEP_TURNS]

    def forget(self, name: str = "") -> None:
        with self._lock:
            if name:
                self._history.pop(name, None)
            else:
                self._history.clear()

    def messages(self, spec: Specialist, question: str, keep: bool) -> list[dict]:
        msgs = [{"role": "system", "content": system_for(spec, self._profile())}]
        if keep:
            for q, a in self._history.get(spec.name, []):
                msgs += [{"role": "user", "content": q}, {"role": "assistant", "content": a}]
        msgs.append({"role": "user", "content": question})
        return msgs

    def ask(self, name: str, question: str, *, deep: bool = False, keep: bool = True,
            timeout: float = 300, log=print, level: str = "", skip: tuple[str, ...] = ()) -> tuple[str, bool]:
        spec = self.roster[name]
        msgs = self.messages(spec, question, keep)
        tools = [TOOLS[t] for t in spec.tools if t in TOOLS]
        schemas = [t.schema() for t in tools] or None
        model = "opus" if deep else spec.model
        effort = "high" if deep else spec.effort
        route = {k: v for k, v in (("level", level), ("skip", tuple(skip))) if v}
        skip = tuple(skip)
        found: list[str] = []

        def use(c) -> str:
            tool = TOOLS.get(c.name)
            try:
                result = tool.run(c.args or {}) if tool and tool in tools else f"error: no tool {c.name}"
            except Exception as e:
                result = f"error: {e}"
            log(f"[Specialists] {name} used {c.name}")
            if "error:" not in str(result):
                found.append(str(result)[:3000])
            return result

        from core import models

        try:
            llm = self._llm(name)
            text = ""
            models.note_rung("")
            for _ in range(MAX_TOOL_ROUNDS + 1):
                text, calls = llm.complete(msgs, schemas, timeout=timeout, model=model, effort=effort,
                                           run_tool=use if tools else None, **route)
                if not calls:
                    break
                if models.last_rung() not in ("", "gemini"):
                    route["skip"] = tuple(dict.fromkeys(skip + ("gemini",)))
                msgs.append({"role": "assistant", "content": text, "tool_calls": [
                    {"function": {"name": c.name, "arguments": json.dumps(c.args, ensure_ascii=False)}}
                    for c in calls]})
                for c in calls:
                    msgs.append({"role": "tool", "name": c.name, "content": use(c)})
            else:
                text = text or "I ran out of steps before finishing."
        except Exception as e:
            if not spec.offline:
                raise
            log(f"[Specialists] {name} on the reserve model: {e}")
            known = "\n\nValues already computed for this question:\n" + "\n\n".join(found[-3:]) if found else ""
            got = self._offline(system_for(spec), question + known)
            text, computed = got if isinstance(got, tuple) else (got, False)
            computed = computed or bool(found)
            if not text:
                raise RuntimeError(f"no model answered: {e}") from e
            if not computed:
                from core import session_rules

                text = ("(rezervni model, računi nisu provereni) " if session_rules.is_serbian()
                        else "(reserve model, calculations not checked) ") + text
            return text, False
        self.remember(name, question, text)
        return text, True

    def panel(self, question: str, names: list[str], *, deep: bool = False, log=print) -> str:
        names = [n for n in dict.fromkeys(names) if n in self.roster][:PANEL_MAX]
        if not names:
            raise ValueError("no specialists for the panel")

        def one(n):
            try:
                return n, self.ask(n, question, deep=deep, keep=False, log=log)[0]
            except Exception as e:
                return n, f"(no answer: {e})"

        with ThreadPoolExecutor(max_workers=len(names)) as pool:
            answers = list(pool.map(one, names))
        if len(answers) == 1:
            return answers[0][1]
        body = "\n\n".join(f"### {self.roster[n].title}\n{a}" for n, a in answers)
        moderator = (
            "You chair a panel of engineering specialists. Combine their answers into one. Start with "
            "one or two short spoken sentences with the combined answer, then a line with three dashes, "
            "then Markdown with: the agreed answer, every point where they disagree and which view the "
            "evidence supports, open questions, and a short section per specialist. Do not invent numbers "
            "that no specialist computed. Reply in English.")
        from core import session_rules as _sr

        if _sr.lang_line():
            moderator += " " + _sr.lang_line()
        msgs = [{"role": "system", "content": moderator},
                {"role": "user", "content": f"Question: {question}\n\nPanel answers:\n\n{body}"}]
        try:
            llm = self._llm("_panel")
            text, calls = llm.complete(msgs, None, timeout=300, model="opus" if deep else "sonnet",
                                       effort="medium")
            return text or body
        except Exception as e:
            log(f"[Specialists] panel summary failed: {e}")
            return "The panel answered; the combined summary failed.\n---\n" + body


def _claude():
    from core.router import Router

    return Router("specialist", rescue=True)


def _offline(system: str, question: str) -> tuple[str, bool]:
    from core import gemini

    def ask(extra: str) -> str:
        return gemini.text(f"{system}\n\nQuestion:\n{question}\n\n{extra}", tier=gemini.SMART, timeout_ms=40_000)

    extra = ("You cannot call tools now. If the answer needs any calculation, reply only with one ```python block "
             "that computes and prints every value (sympy and numpy are available); you will get its output and "
             "answer then. Otherwise answer now.")
    draft = ask(extra)
    code = CODE.search(draft)
    if not code or "\n---" in draft:
        return draft, False
    for last in (False, True):
        out = pycalc.run(code.group(1), timeout=20)
        if "error:" not in out:
            return ask(f"These values were computed for you:\n{out}\n\nWrite the answer now from these values "
                       "only, in the required form, without code."), True
        if last:
            break
        code = CODE.search(ask(f"{extra}\n\nThis code failed:\n{code.group(1)}\n\n{out}\n\nCorrect it.")) or code
    return ask("You cannot calculate now. Answer with the method and formulas, and say that no number was "
               "computed."), False


def _profile() -> str:
    try:
        from core import profile

        return profile.block()
    except Exception:
        return ""


def say(player, instruction: str) -> None:
    fn = getattr(player, "request_say", None) if player else None
    if callable(fn):
        fn(instruction)


def present(player, title: str, question: str, text: str) -> None:
    from core.charts import extract

    if not ASKS_CODE.search(question):
        text = CODE.sub("", text).strip() or text
    spoken, _, detail = text.partition("\n---")
    spoken, detail = spoken.strip(), detail.strip()
    if player:
        try:
            player.show_content(title, detail or text)
        except Exception:
            pass
    say(player, (
        f"The {title} answer to \"{question[:200]}\" is on the screen. Say this to the user now, "
        f"naturally, without adding to it: {extract(spoken or detail)[0][:600]}"))


def _extend() -> None:
    try:
        from core.market import kit

        kit.register()
    except Exception as e:
        print(f"[Specialists] market tools not loaded: {e}")


_DESK: Desk | None = None


def desk() -> Desk:
    global _DESK
    if _DESK is None:
        _extend()
        _DESK = Desk()
    return _DESK

"""The user's own Claude subscription as the language model.

Runs the Claude Agent SDK in a long-lived Node process signed in through
Claude Code, so no API key is involved. The assistant's tools reach the model
through a small MCP server inside that process; each call is handed back here
as an ordinary tool call, so the pipeline runs it exactly as it runs a call
from any other model.
"""
from __future__ import annotations

import asyncio
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import weakref
import time
from pathlib import Path
from typing import Any, AsyncIterator, Optional

from .base import Field, FunctionCall

RUNNER_DIR = Path(__file__).with_name("claude_account")
RUNNER = RUNNER_DIR / "runner.mjs"
SDK_DIR = RUNNER_DIR / "node_modules" / "@anthropic-ai" / "claude-agent-sdk"
PREFIX = "VX "
READY_TIMEOUT = 60.0
TURN_TIMEOUT = 300.0
POLL = 0.02

# English stems first; the Serbian stems (izracuna, objasn, uporedi, ...) match spoken Serbian requests.
HEAVY = re.compile(
    r"izra[cč]una|analiz|obja[sš]n|uporedi|upore[dđ]|dokaz|doka[zž]i|optimiz|simulac|"
    r"isplanir|plan\b|istra[zž]i|napi[sš]i kod|\bkod\b|program|projektuj|dizajn|"
    r"calculat|analy|explain|compare|prove|optimi|simulat|research|write code|design",
    re.IGNORECASE,
)


class RunnerError(RuntimeError):
    def __init__(self, message: str, auth: bool = False):
        super().__init__(message)
        self.auth = auth


def _node() -> Optional[str]:
    return shutil.which("node")


def _npm() -> Optional[str]:
    return shutil.which("npm.cmd") or shutil.which("npm")


def available() -> bool:
    return _node() is not None and (SDK_DIR.exists() or _npm() is not None)


def ensure_installed() -> None:
    if SDK_DIR.exists() or os.environ.get("CLAUDE_RUNNER_SDK"):
        return
    npm = _npm()
    if not npm:
        raise RunnerError("Node.js with npm is needed for the Claude account")
    subprocess.run([npm, "install", "--omit=dev", "--no-audit", "--no-fund"],
                   cwd=RUNNER_DIR, check=True, capture_output=True, timeout=600)


def text_of(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        out = []
        for part in content:
            if isinstance(part, dict):
                if part.get("type") == "text" or "text" in part:
                    out.append(str(part.get("text", "")))
                elif part.get("type") in ("image_url", "image", "input_image"):
                    out.append("[image]")
            else:
                out.append(str(part))
        return "\n".join(p for p in out if p)
    return str(content)


def transcript(messages: list[dict]) -> str:
    lines = []
    for m in messages:
        role = m.get("role")
        if role == "system":
            continue
        if role == "tool":
            lines.append(f"[tool {m.get('name', '')}] {text_of(m.get('content'))}")
            continue
        body = text_of(m.get("content"))
        for call in m.get("tool_calls") or []:
            fn = call.get("function", {})
            body += f"\n[called {fn.get('name', '')} {fn.get('arguments', '')}]"
        if body.strip():
            lines.append(f"{'User' if role == 'user' else 'Assistant'}: {body.strip()}")
    return "\n\n".join(lines)


def anthropic_tools(tools: list[dict] | None) -> list[dict]:
    out = []
    for t in tools or []:
        fn = t.get("function") if t.get("type") == "function" else None
        if fn:
            out.append({"name": fn.get("name"), "description": fn.get("description", ""),
                        "input_schema": fn.get("parameters") or {"type": "object", "properties": {}}})
        elif t.get("name"):
            out.append(t)
    return out


_RUNNERS: "weakref.WeakSet[Runner]" = weakref.WeakSet()


def close_idle() -> int:
    """Ends runner processes nobody is using. The next question starts a new one."""
    closed = 0
    for runner in list(_RUNNERS):
        if runner._proc is not None and runner.busy.acquire(blocking=False):
            try:
                runner.close()
                closed += 1
            finally:
                runner.busy.release()
    return closed


SPARE_IDLE_S = 900.0
_reaper: Optional[threading.Thread] = None
_reaper_lock = threading.Lock()
_reaper_pause = threading.Event()


def close_spare(now: float | None = None) -> int:
    now = time.monotonic() if now is None else now
    closed = 0
    for runner in list(_RUNNERS):
        if not runner.spare or runner._proc is None or not runner.busy.acquire(blocking=False):
            continue
        try:
            if now - runner.used_at >= SPARE_IDLE_S:
                runner.close()
                closed += 1
        finally:
            runner.busy.release()
    return closed


def _reap() -> None:
    while True:
        _reaper_pause.wait(60.0)
        try:
            if close_spare():
                print("[Runner] closed, unused for a while")
        except Exception as e:
            print(f"[Runner] {type(e).__name__}: {e}")


def _start_reaper() -> None:
    global _reaper
    with _reaper_lock:
        if _reaper is None:
            _reaper = threading.Thread(target=_reap, daemon=True, name="runner-reaper")
            _reaper.start()


class Runner:
    def __init__(self, spare: bool = False) -> None:
        _RUNNERS.add(self)
        self.spare = spare
        self.used_at = time.monotonic()
        self._proc: Optional[subprocess.Popen] = None
        self._events: "queue.Queue[dict]" = queue.Queue()
        self._lock = threading.Lock()
        self.busy = threading.Lock()
        self._counter = 0

    def start(self) -> None:
        with self._lock:
            if self._proc and self._proc.poll() is None:
                return
            ensure_installed()
            node = _node()
            if not node:
                raise RunnerError("Node.js is not installed")
            env = dict(os.environ)
            env.pop("ANTHROPIC_API_KEY", None)
            env.pop("ANTHROPIC_AUTH_TOKEN", None)
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if sys.platform == "win32" else 0
            self._proc = subprocess.Popen(
                [node, str(RUNNER)], cwd=RUNNER_DIR, env=env,
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", errors="replace", bufsize=1,
                creationflags=flags,
            )
            self._events = queue.Queue()
            threading.Thread(target=self._read, args=(self._proc, self._events), daemon=True).start()
            threading.Thread(target=self._drain, args=(self._proc,), daemon=True).start()
        deadline = time.monotonic() + READY_TIMEOUT
        while time.monotonic() < deadline:
            try:
                ev = self._events.get(timeout=0.5)
            except queue.Empty:
                if self._proc.poll() is not None:
                    break
                continue
            if ev.get("event") == "ready":
                return
        raise RunnerError("the Claude runner did not start")

    @staticmethod
    def _read(proc: subprocess.Popen, events: "queue.Queue[dict]") -> None:
        for line in proc.stdout:
            if not line.startswith(PREFIX):
                continue
            try:
                events.put(json.loads(line[len(PREFIX):]))
            except ValueError:
                continue
        events.put({"event": "exit"})

    @staticmethod
    def _drain(proc: subprocess.Popen) -> None:
        for _ in proc.stderr:
            pass

    def next_id(self) -> str:
        self._counter += 1
        return f"r{self._counter}"

    def send(self, payload: dict) -> None:
        self.start()
        self._proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._proc.stdin.flush()

    def poll(self) -> Optional[dict]:
        try:
            return self._events.get_nowait()
        except queue.Empty:
            return None

    def close(self) -> None:
        proc, self._proc = self._proc, None
        if proc and proc.poll() is None:
            try:
                proc.stdin.close()
                proc.wait(timeout=5)
            except Exception:
                proc.kill()


class ClaudeAccountLLM:
    caps = {"tools": True, "tool_format": "anthropic", "vision": False}

    def __init__(self, cfg: dict):
        self.model = str(cfg.get("model") or "opus")
        self.fast_model = str(cfg.get("fast_model") or "sonnet")
        self.effort = str(cfg.get("effort") or "medium")
        self.fast_effort = str(cfg.get("fast_effort") or "low")
        self.web = bool(cfg.get("web", True))
        self.max_turns = int(cfg.get("max_turns") or 20)
        self._runner = Runner()
        self._session = ""
        self._session_count = 0
        self._signature = ""
        self._users: list[str] = []
        self._turn = ""
        self._pending: dict[str, str] = {}
        self._side: Optional[Runner] = None
        self._side_lock = threading.Lock()
        self._side_count = 0
        self._named: dict[str, Runner] = {}
        self._epoch: dict[str, int] = {}
        self.label = "chat"
        self.persist = False    # keep the conversation on disk, so it survives a restart
        self.resume = ""        # id of the kept conversation

    def _note(self, ev: dict, session: str = "") -> None:
        try:
            from core import usage

            usage.record(self.label, ev.get("model") or self.model, ev.get("usage"),
                         ev.get("turns") or 0, session)
        except Exception:
            pass

    def choose(self, text: str) -> tuple[str, str]:
        if len(text) > 160 or HEAVY.search(text) or text.startswith("Think this through"):
            return self.model, self.effort
        return self.fast_model, self.fast_effort

    def _config(self, system: str, tools: list[dict] | None, model: str, effort: str) -> dict:
        return {
            "system_prompt": system,
            "tools": tools or [],
            "model": model,
            "effort": effort,
            "web": self.web,
            "max_turns": self.max_turns,
            "persist": self.persist,
            "resume": self.resume,
        }

    async def warmup(self, system: str = "", tools: list[dict] | None = None) -> None:
        await asyncio.to_thread(self._runner.start)

    async def chat(self, messages: list[dict], tools: list[dict] | None = None,
                   *, stream: bool = True) -> AsyncIterator[dict]:
        results = self._tool_results(messages)
        if results:
            for call_id, content in results:
                self._runner.send({"type": "result", "call_id": call_id, "content": content})
                self._pending.pop(call_id, None)
        else:
            await self._abandon()
            await asyncio.to_thread(self._runner.start)
            self._begin(messages, tools)
        async for ev in self._stream():
            yield ev

    def _tool_results(self, messages: list[dict]) -> list[tuple[str, str]]:
        if not self._turn or not self._pending:
            return []
        out = []
        for m in reversed(messages):
            if m.get("role") != "tool":
                break
            call_id = str(m.get("tool_call_id") or "")
            if call_id in self._pending:
                out.append((call_id, text_of(m.get("content"))))
        return list(reversed(out))

    def _begin(self, messages: list[dict], tools: list[dict] | None) -> None:
        system = next((text_of(m.get("content")) for m in messages if m.get("role") == "system"), "")
        dialogue = [m for m in messages if m.get("role") != "system"]
        users = [text_of(m.get("content")) for m in dialogue if m.get("role") == "user"]
        latest = users[-1] if users else ""
        signature = json.dumps([system, [t.get("name") for t in tools or []]], ensure_ascii=False)
        model, effort = self.choose(latest)

        if self._session and signature == self._signature and (self.persist or self._continues(users[:-1])):
            prompt = latest
        else:
            self._session_count += 1
            self._session = f"s{self._session_count}"
            self._signature = signature
            earlier = dialogue[:-1] if dialogue and dialogue[-1].get("role") == "user" else dialogue
            history = "" if self.resume else transcript(earlier)
            prompt = (f"Conversation so far:\n{history}\n\nCurrent request:\n{latest}"
                      if history else latest)
        self._users = users
        self._turn = self._runner.next_id()
        self._pending = {}
        self._runner.send({
            "id": self._turn,
            "session": self._session,
            "config": self._config(system, tools, model, effort),
            "model": model,
            "effort": effort,
            "prompt": prompt,
        })

    def _continues(self, prior: list[str]) -> bool:
        if not self._users:
            return not prior
        k = min(len(prior), len(self._users))
        return k > 0 and prior[-k:] == self._users[-k:]

    async def _stream(self) -> AsyncIterator[dict]:
        turn = self._turn
        deadline = time.monotonic() + TURN_TIMEOUT
        handed_off = False
        try:
            while True:
                ev = self._runner.poll()
                if ev is None:
                    if time.monotonic() > deadline:
                        raise RunnerError("the model did not answer in time")
                    await asyncio.sleep(POLL)
                    continue
                kind = ev.get("event")
                if kind == "exit":
                    self._reset()
                    raise RunnerError("the Claude runner stopped")
                if ev.get("id") != turn:
                    continue
                if kind == "delta":
                    deadline = time.monotonic() + TURN_TIMEOUT
                    yield {"text": ev.get("text", "")}
                elif kind == "call":
                    call_id = str(ev.get("call_id"))
                    self._pending[call_id] = str(ev.get("name"))
                    handed_off = True
                    yield {"tool_calls": [FunctionCall(id=call_id, name=str(ev.get("name")),
                                                       args=ev.get("args") or {})]}
                    return
                elif kind == "done":
                    self._note(ev, self.label if self.persist else "")
                    if self.persist:
                        self.resume = str(ev.get("session_id") or self.resume)
                    self._turn = ""
                    self._pending = {}
                    return
                elif kind == "error":
                    self._reset()
                    raise RunnerError(str(ev.get("content") or "request failed"),
                                      auth=bool(ev.get("auth_error")))
        finally:
            if not handed_off and self._turn == turn and turn:
                self._interrupt()

    def _interrupt(self) -> None:
        try:
            self._runner.send({"type": "interrupt"})
        except Exception:
            self._reset()

    async def _abandon(self) -> None:
        if not self._turn:
            return
        turn = self._turn
        self._interrupt()
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            ev = self._runner.poll()
            if ev is None:
                await asyncio.sleep(POLL)
                continue
            if ev.get("event") == "exit" or (ev.get("id") == turn and ev.get("event") in ("done", "error")):
                break
        self._reset()

    def _reset(self) -> None:
        self._turn = ""
        self._pending = {}
        self._session = ""
        self._users = []

    def complete(self, messages: list[dict], tools: list[dict] | None = None,
                 *, timeout: float | None = None,
                 temperature: float | None = None,
                 model: str | None = None, effort: str | None = None,
                 session: str | None = None, run_tool=None) -> tuple[str, list[FunctionCall]]:
        """One answer for side calls. A named session stays open and warm between calls."""
        with self._side_lock:
            runner = self._runner_for(session)
        with runner.busy:
            runner.used_at = time.monotonic()
            _start_reaper()
            runner.start()
            system = next((text_of(m.get("content")) for m in messages if m.get("role") == "system"), "")
            dialogue = [m for m in messages if m.get("role") != "system"]
            if dialogue and dialogue[-1].get("role") == "user":
                history = "" if session else transcript(dialogue[:-1])
                latest = text_of(dialogue[-1].get("content"))
                prompt = f"Conversation so far:\n{history}\n\nCurrent request:\n{latest}" if history else latest
            else:
                latest = ""
                prompt = transcript(dialogue) + "\n\nContinue from the tool results above."
            chosen_model, chosen_effort = self.choose(latest or prompt)
            model, effort = model or chosen_model, effort or chosen_effort
            turn = runner.next_id()
            if session:
                from core import usage

                epoch = self._epoch.get(session, 0)
                if usage.stale(f"{session}.{epoch}" if epoch else session):
                    epoch += 1
                    self._epoch[session] = epoch
                key = f"{session}.{epoch}" if epoch else session
            else:
                self._side_count += 1
                key = f"side{self._side_count}"
            runner.send({
                "id": turn,
                "session": key,
                "config": self._config(system, anthropic_tools(tools), model, effort),
                "model": model,
                "effort": effort,
                "prompt": prompt,
            })
            out = self._collect(runner, turn, timeout or TURN_TIMEOUT, keep=bool(session), run_tool=run_tool)
            runner.used_at = time.monotonic()
            done = getattr(runner, "last_done", None)
            if done:
                runner.last_done = None
                label = self.label if self.label != "chat" else (session or "side")
                prior, self.label = self.label, label
                try:
                    self._note(done, key if session else "")
                finally:
                    self.label = prior
            return out

    def _runner_for(self, session: str | None) -> Runner:
        if session:
            if session not in self._named:
                self._named[session] = Runner(spare=True)
            return self._named[session]
        if self._side is None:
            self._side = Runner(spare=True)
        return self._side

    def prewarm(self, session: str, system: str = "", model: str | None = None,
                effort: str | None = None) -> None:
        """Start a named session ahead of its first question, so it answers warm."""
        with self._side_lock:
            runner = self._runner_for(session)
        with runner.busy:
            runner.start()
            runner.send({"type": "open", "id": runner.next_id(), "session": session,
                         "config": self._config(system, [], model or self.fast_model,
                                                effort or self.effort)})

    @staticmethod
    def _collect(runner: Runner, turn: str, timeout: float,
                 keep: bool = False, run_tool=None) -> tuple[str, list[FunctionCall]]:
        text: list[str] = []
        deadline = time.monotonic() + timeout
        while True:
            ev = runner.poll()
            if ev is None:
                if time.monotonic() > deadline:
                    runner.send({"type": "interrupt" if keep else "close"})
                    raise RunnerError("the model did not answer in time")
                time.sleep(POLL)
                continue
            kind = ev.get("event")
            if kind == "exit":
                raise RunnerError("the Claude runner stopped")
            if ev.get("id") != turn:
                continue
            if kind == "delta":
                text.append(ev.get("text", ""))
            elif kind == "call":
                call = FunctionCall(id=str(ev.get("call_id")), name=str(ev.get("name")),
                                    args=ev.get("args") or {})
                if run_tool:
                    text.clear()
                    runner.send({"type": "result", "call_id": call.id, "content": str(run_tool(call))})
                    continue
                runner.send({"type": "close"})
                return "".join(text).strip(), [call]
            elif kind == "done":
                runner.last_done = ev
                return ("".join(text) or ev.get("content") or "").strip(), []
            elif kind == "error":
                raise RunnerError(str(ev.get("content") or "request failed"),
                                  auth=bool(ev.get("auth_error")))

    def close(self) -> None:
        self._runner.close()
        if self._side is not None:
            self._side.close()
        for runner in self._named.values():
            runner.close()


def _make(cfg: dict) -> ClaudeAccountLLM:
    return ClaudeAccountLLM(cfg)


PROVIDER = {
    "id": "claude_account",
    "kind": "llm",
    "label": "Claude (your account)",
    "hint": "Your Claude subscription through Claude Code - no API key",
    "requires": (),
    "needs": (
        Field("model", "Model for hard questions", kind="choice",
              choices=("opus", "sonnet", "haiku"), default="opus"),
        Field("fast_model", "Model for quick replies", kind="choice",
              choices=("sonnet", "haiku", "opus"), default="sonnet"),
        Field("effort", "Effort for hard questions", kind="choice",
              choices=("low", "medium", "high", "max"), default="medium",
              required=False, advanced=True),
        Field("fast_effort", "Effort for quick replies", kind="choice",
              choices=("low", "medium", "high"), default="low",
              required=False, advanced=True),
        Field("web", "Web search", kind="bool", default=True, required=False,
              advanced=True),
    ),
    "caps": {"tools": True, "tool_format": "anthropic"},
    "factory": _make,
}

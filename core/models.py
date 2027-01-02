from __future__ import annotations

import itertools
import json
import os
import re
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Callable

from core.strong_work import is_strong
from providers.base import FunctionCall

EASY, NORMAL, HARD = "easy", "normal", "hard"
GRADES = (EASY, NORMAL, HARD)
CHEAP = ("gemini", "deepseek", "ollama")
OWN = "own"
EXTRA = {
    "groq": {"base_url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-120b",
             "strong_model": "", "key_env": "GROQ_API_KEY", "timeout": 60},
    "openrouter": {"base_url": "https://openrouter.ai/api/v1", "model": "openrouter/free",
                   "strong_model": "", "key_env": "OPENROUTER_API_KEY", "timeout": 120},
    "mistral": {"base_url": "https://api.mistral.ai/v1", "model": "mistral-small-latest",
                "strong_model": "mistral-large-latest", "key_env": "MISTRAL_API_KEY", "timeout": 90},
}
DEFAULT_ORDER = ("gemini", "deepseek", "groq", "openrouter", "mistral", "ollama")
TITLES = {"gemini": "GEMINI", "deepseek": "DEEPSEEK", "ollama": "OLLAMA", "claude": "CLAUDE", "manus": "MANUS",
          OWN: "MY MODEL"}
KEYS_FILE = Path.home() / ".vortis" / "cloud-keys.env"
QUOTA_COOL = 600.0
FAIL_COOL = 45.0
CLAUDE_COOL = 1800.0
PATIENCE = 20.0
PROBE_TTL = 30.0
THINK = re.compile(r"<think>.*?</think>\s*", re.S)
SPENT = re.compile(r"(?:usage|weekly|session|hour|opus|sonnet) limit|limit reached|hit your .{0,30}limit", re.I)
QUOTA = ("429", "quota", "rate limit", "resource_exhausted", "insufficient balance", "402")

DEFAULTS = {
    "order": list(DEFAULT_ORDER),
    "claude": "hard",
    "gemini": {},
    "deepseek": {"base_url": "https://api.deepseek.com/v1", "model": "deepseek-flash",
                 "strong_model": "deepseek-v4-pro", "timeout": 120},
    "ollama": {"base_url": "", "model": "", "timeout": 240},
    "manus": {"base_url": "https://api.manus.ai/v2", "profile": "standard"},
}


class NoModel(RuntimeError):
    pass


class BadAnswer(RuntimeError):
    pass


def settings() -> dict:
    try:
        from memory.config_manager import load_api_keys

        raw = load_api_keys().get("cascade")
    except Exception:
        raw = None
    out = {k: (dict(v) if isinstance(v, dict) else list(v) if isinstance(v, list) else v)
           for k, v in DEFAULTS.items()}
    for k, v in (raw if isinstance(raw, dict) else {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k].update(v)
        else:
            out[k] = v
    return out


def secret(name: str) -> str:
    if os.environ.get(name, "").strip():
        return os.environ[name].strip()
    try:
        lines = KEYS_FILE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return ""
    for line in lines:
        key, sep, value = line.partition("=")
        if sep and key.strip() == name:
            return value.strip().strip('"').strip("'")
    return ""


def grade(task: str, deep: bool = False, tools: bool = False) -> str:
    from core.router import is_complex

    task = str(task or "")
    if is_complex(task, deep):
        return HARD
    if len(task) < 80 and "\n" not in task.strip() and not tools:
        return EASY
    return NORMAL


def last_user(messages: list[dict]) -> str:
    from core.router import _text

    for m in reversed(messages or []):
        if m.get("role") == "user":
            return _text(m.get("content"))
    return ""


def check(text: str, calls: list[dict], decls: list[dict] | None) -> str:
    if not (text or "").strip() and not calls:
        return "empty answer"
    allowed = {d.get("name") for d in decls or []}
    for c in calls or []:
        if c.get("name") not in allowed:
            return f"called a tool that does not exist: {c.get('name')}"
    return ""


class Tracker:
    def __init__(self):
        self._lock = threading.Lock()
        self._ids = itertools.count(1)
        self._live: dict[int, dict] = {}
        self.calls: dict[str, int] = {}
        self.failures: dict[str, int] = {}
        self.last: dict = {}
        self.listeners: list[Callable[[dict], None]] = []

    @contextmanager
    def run(self, rung: str, model: str = "", job: str = ""):
        n = next(self._ids)
        entry = {"rung": rung, "model": model, "job": job, "since": time.time()}
        with self._lock:
            self._live[n] = entry
        self._publish()
        ok = False
        try:
            yield entry
            ok = True
        finally:
            with self._lock:
                self._live.pop(n, None)
                bucket = self.calls if ok else self.failures
                bucket[rung] = bucket.get(rung, 0) + 1
                self.last = {**entry, "ok": ok, "seconds": round(time.time() - entry["since"], 2)}
            self._publish()

    def active(self) -> dict | None:
        with self._lock:
            if not self._live:
                return None
            return dict(self._live[max(self._live)])

    def busy(self) -> list[dict]:
        with self._lock:
            return [dict(self._live[k]) for k in sorted(self._live)]

    def snapshot(self) -> dict:
        with self._lock:
            return {"active": dict(self._live[max(self._live)]) if self._live else None,
                    "busy": [dict(v) for _, v in sorted(self._live.items())],
                    "last": dict(self.last), "calls": dict(self.calls), "failures": dict(self.failures)}

    def _publish(self) -> None:
        snap = self.snapshot()
        for fn in list(self.listeners):
            try:
                fn(snap)
            except Exception:
                pass


TRACKER = Tracker()
_local = threading.local()


def last_rung() -> str:
    return getattr(_local, "rung", "")


def note_rung(rung: str) -> None:
    _local.rung = rung
_cool: dict[str, float] = {}
_cool_lock = threading.Lock()
_alive: dict[str, tuple[float, bool]] = {}


def cooling(rung: str) -> bool:
    with _cool_lock:
        return _cool.get(rung, 0.0) > time.monotonic()


def cool(rung: str, error: str) -> None:
    low = error.lower()
    seconds = QUOTA_COOL if any(q in low for q in QUOTA) else FAIL_COOL
    if rung == "claude":
        seconds = CLAUDE_COOL
    with _cool_lock:
        _cool[rung] = time.monotonic() + seconds


def reset_cooling(rung: str = "") -> None:
    with _cool_lock:
        if rung:
            _cool.pop(rung, None)
            return
        _cool.clear()
    _alive.clear()


LOCAL_FIRST = ("qwen3.5:4b", "qwen3.5:9b", "qwen3:4b", "qwen3.5:2b", "qwen3:8b")


def ollama_config(cfg: dict, probe: bool = True) -> dict:
    out = dict(cfg.get("ollama") or {})
    if not out.get("base_url") or not out.get("model"):
        try:
            from core import llm_client

            url, model = llm_client.get_llm_settings()
        except Exception:
            url, model = "http://127.0.0.1:11434", ""
        url = url.replace("://localhost", "://127.0.0.1")
        out.setdefault("base_url", "")
        out["base_url"] = out["base_url"] or (url if url.rstrip("/").endswith("/v1") else url.rstrip("/") + "/v1")
        out["model"] = out.get("model") or model
    installed = ollama_installed(out["base_url"]) if probe else last_installed(out["base_url"])
    if installed and out.get("model") and not _has_model(installed, out["model"]):
        out["model"] = next((m for m in LOCAL_FIRST if m in installed), installed[0])
    return out


_installed: dict[str, tuple[float, list[str]]] = {}


def _has_model(installed: list[str], name: str) -> bool:
    name = str(name or "")
    return name in installed or (":" not in name and f"{name}:latest" in installed)


def _root(base: str) -> str:
    root = str(base or "").rstrip("/")
    return root[:-3] if root.endswith("/v1") else root


def last_installed(base: str) -> list[str]:
    hit = _installed.get(_root(base))
    return hit[1] if hit else []


def _http(base: str):
    import httpx

    return httpx.Client(timeout=1.5, trust_env=False, verify=not base.lower().startswith("http://"))


def ollama_installed(base: str) -> list[str]:
    root = _root(base)
    hit = _installed.get(root)
    now = time.monotonic()
    if hit and now - hit[0] < 300:
        return hit[1]
    names: list[str] = []
    try:
        with _http(root) as cl:
            r = cl.get(root + "/api/tags")
            if r.status_code < 400:
                names = [str(m.get("name") or "") for m in r.json().get("models") or [] if m.get("name")]
    except Exception:
        names = []
    _installed[root] = (now, names)
    return names


def extra_names(cfg: dict) -> tuple[str, ...]:
    names = list(EXTRA)
    for k, v in (cfg.get("extra") or {}).items():
        if isinstance(v, dict) and k not in names and k not in CHEAP:
            names.append(k)
    return tuple(names)


def extra_config(rung: str, cfg: dict) -> dict:
    out = dict(EXTRA.get(rung) or {})
    out.update((cfg.get("extra") or {}).get(rung) or {})
    out["api_key"] = (out.get("api_key") or secret(str(out.get("key_env") or f"{rung.upper()}_API_KEY"))).strip()
    return out


def known(cfg: dict) -> tuple[str, ...]:
    return CHEAP + extra_names(cfg)


def deepseek_config(cfg: dict) -> dict:
    out = dict(cfg.get("deepseek") or {})
    out["api_key"] = (out.get("api_key") or secret("DEEPSEEK_API_KEY")).strip()
    return out


def _ollama_up(base: str) -> bool:
    hit = _alive.get(base)
    now = time.monotonic()
    if hit and now - hit[0] < PROBE_TTL:
        return hit[1]
    ok = False
    try:
        with _http(base) as cl:
            ok = cl.get(base.rstrip("/") + "/models").status_code < 400
    except Exception:
        ok = False
    _alive[base] = (now, ok)
    return ok


def configured(rung: str, cfg: dict | None = None, probe: bool = True) -> bool:
    cfg = cfg or settings()
    if rung == OWN:
        from memory.config_manager import get_provider_config, own_model
        from providers import registry

        pid = own_model()
        return bool(pid) and not registry.missing_fields(pid, get_provider_config(pid))
    if rung == "gemini":
        try:
            from core import gemini

            return bool(gemini.api_key())
        except Exception:
            return False
    if rung == "deepseek":
        return bool(deepseek_config(cfg)["api_key"])
    if rung == "ollama":
        oc = ollama_config(cfg, probe)
        if not oc.get("model"):
            return False
        if not probe:
            hit = _alive.get(oc["base_url"])
            return hit[1] if hit else True
        return _ollama_up(oc["base_url"])
    if rung == "manus":
        return bool((cfg.get("manus") or {}).get("api_key") or secret("MANUS_API_KEY"))
    if rung in extra_names(cfg):
        conf = extra_config(rung, cfg)
        return bool(conf.get("api_key") and conf.get("base_url") and conf.get("model"))
    if rung == "claude":
        from core import usage

        return not usage.over_budget()
    return False


def model_of(rung: str, level: str, cfg: dict, probe: bool = True) -> str:
    if rung == OWN:
        from memory.config_manager import get_provider_config, own_model

        return str(get_provider_config(own_model()).get("model") or "")
    if rung == "deepseek":
        dc = cfg.get("deepseek") or {}
        return str((dc.get("strong_model") if level == HARD else "") or dc.get("model") or "")
    if rung == "ollama":
        return str(ollama_config(cfg, probe).get("model") or "")
    if rung == "gemini":
        return "smart"
    if rung in extra_names(cfg):
        ec = extra_config(rung, cfg)
        return str((ec.get("strong_model") if level == HARD else "") or ec.get("model") or "")
    return ""


def ladder(level: str, cfg: dict | None = None, rescue: bool = False) -> list[str]:
    cfg = cfg or settings()
    names = known(cfg)
    order = [r for r in (cfg.get("order") or []) if r in names] or list(DEFAULT_ORDER)
    rungs = [r for r in dict.fromkeys(order) if not cooling(r) and configured(r, cfg)]
    from memory.config_manager import own_model

    if own_model() and not cooling(OWN) and configured(OWN, cfg):
        rungs.insert(0, OWN)
    mode = str(cfg.get("claude") or "hard").lower()
    if (mode == "always" or (mode != "never" and (level == HARD or rescue))) and not cooling("claude") \
            and configured("claude", cfg):
        rungs.append("claude")
    return rungs


_clients: dict[tuple, object] = {}


def _compat(conf: dict):
    key = (conf.get("base_url"), conf.get("model"), conf.get("api_key"), conf.get("timeout"))
    if key not in _clients:
        from providers.llm_openai import OpenAICompatLLM

        _clients[key] = OpenAICompatLLM(conf)
    return _clients[key]


class Cascade:
    def __init__(self, claude: Callable[[], object] | None = None, log: Callable[[str], None] = print,
                 label: str = "side", rescue: bool = False):
        # rescue: Claude answers this caller's normal jobs too, after every cheaper model failed.
        self.rescue = rescue
        self._claude_factory = claude
        self._claude = None
        self.label = label
        self.log = log

    def claude(self):
        if self._claude is None:
            if self._claude_factory:
                self._claude = self._claude_factory()
            else:
                from memory.config_manager import get_provider_config
                from providers import registry

                self._claude = registry.build("claude_account", get_provider_config("claude_account"))
            try:
                self._claude.label = self.label
            except Exception:
                pass
        return self._claude

    def complete(self, messages: list[dict], tools: list[dict] | None = None, *, level: str = "",
                 job: str = "", timeout: float | None = None, temperature: float | None = None,
                 cheap_only: bool = False, skip: tuple[str, ...] = (), **claude_kw):
        from core.router import declarations, turns_from

        system, turns = turns_from(messages)
        level = level if level in GRADES else grade(last_user(messages), tools=bool(tools))
        reply = self.turn(system, turns, declarations(tools) or None, level=level, job=job, timeout=timeout,
                          temperature=temperature, cheap_only=cheap_only, skip=tuple(skip),
                          claude=lambda: self.claude().complete(messages, tools, timeout=timeout,
                                                                temperature=temperature, **claude_kw))
        return reply["text"], [FunctionCall(id=c["id"], name=c["name"], args=c["args"]) for c in reply["calls"]]

    def turn(self, system: str, turns: list[dict], decls: list[dict] | None = None, *, level: str = NORMAL,
             job: str = "", timeout: float | None = None, temperature: float | None = None,
             cheap_only: bool = False, claude: Callable[[], tuple] | None = None,
             skip: tuple[str, ...] = (), budget: float | None = None) -> dict:
        cfg = settings()
        extra = {"rescue": True} if self.rescue else {}
        rungs = [r for r in ladder(level if level in GRADES else NORMAL, cfg, **extra) if r not in skip]
        if cheap_only:
            rungs = [r for r in rungs if r != "claude"]
        asked = next((t.get("text") for t in reversed(turns or []) if t.get("role") == "user" and t.get("text")), "")
        strong = is_strong(asked)
        if strong:
            # Code, repairs and writing go to Claude alone, also on the cheap_only paths.
            mode = str(cfg.get("claude") or "hard").lower()
            own = [r for r in rungs if r == OWN]
            rungs = own + (["claude"] if mode != "never" and "claude" not in skip and not cooling("claude") \
                and configured("claude", cfg) else [])
            if not rungs:
                raise NoModel("code and writing need Claude, which is not available")
        elif level != EASY:
            rungs = [r for r in rungs if r != "ollama"]      # the small local model only answers short things
        if not rungs:
            if any(cooling(r) for r in CHEAP if r not in skip):
                raise NoModel("every cheap model is resting after errors")
            raise NoModel("no model is configured")
        job = job or self.label
        errors = []
        began = time.monotonic()
        for rung in rungs:
            left = None if budget is None else budget - (time.monotonic() - began)
            if left is not None and left <= 1.0:
                errors.append(f"{rung}: skipped, the time for this answer is spent (timeout)")
                continue
            model = model_of(rung, level, cfg)
            try:
                with TRACKER.run(rung, model, job):
                    wait = timeout if left is None else min(timeout or left, left)
                    limit = {} if left is None else {"budget": left}
                    if left is None and self.rescue and rung == "gemini" and rung != rungs[-1]:
                        limit = {"budget": PATIENCE}
                    reply = self._ask(rung, system, turns, decls, level, cfg, wait, temperature, claude, **limit)
                    problem = check(reply["text"], reply["calls"], decls)
                    if problem:
                        raise BadAnswer(problem)
                reply["rung"] = rung
                note_rung(rung)
                return reply
            except Exception as e:
                msg = str(e)
                errors.append(f"{rung}: {msg[:120]}")
                if rung not in ("claude", "gemini") and not isinstance(e, BadAnswer):
                    cool(rung, msg)
                elif rung == "claude" and SPENT.search(msg):
                    cool(rung, msg)
                self.log(f"[Models] {rung} failed for {job}: {msg[:160]}")
        raise NoModel("no model answered: " + "; ".join(errors[-4:]))

    def _ask(self, rung: str, system: str, turns: list[dict], decls, level: str, cfg: dict, timeout,
             temperature, claude, budget: float | None = None) -> dict:
        from core.tasks import brain

        if rung == "gemini":
            extra = {} if budget is None else {"budget": budget}
            if self.rescue:
                return brain.race(system, turns, decls,
                                  head_start=brain.HEDGE_HARD_S if level == HARD else brain.HEDGE_S, **extra)
            return brain.ask(system, turns, decls, providers=False, alone=False, **extra)
        msgs = brain.to_openai(turns, system)
        if not system:
            msgs = msgs[1:]
        if rung == "claude":
            if claude:
                text, calls = claude()
            else:
                text, calls = self.claude().complete(msgs, schema_openai(decls), timeout=timeout,
                                                     temperature=temperature)
        elif rung == OWN:
            from memory.config_manager import get_provider_config, own_model
            from providers import registry

            pid = own_model()
            text, calls = registry.build(pid, get_provider_config(pid)).complete(
                msgs, tools=schema_openai(decls), timeout=timeout or 120, temperature=temperature)
        else:
            if rung == "deepseek":
                conf = deepseek_config(cfg)
            elif rung == "ollama":
                conf = ollama_config(cfg)
            else:
                conf = extra_config(rung, cfg)
            conf = dict(conf, model=model_of(rung, level, cfg))
            text, calls = _compat(conf).complete(msgs, tools=schema_openai(decls),
                                                 timeout=timeout or float(conf.get("timeout") or 120),
                                                 temperature=temperature)
        return {"text": THINK.sub("", text or "").strip(),
                "calls": [{"id": c.id or f"call_{i}_{int(time.time() * 1000)}", "name": c.name,
                           "args": dict(c.args or {}), "sig": ""} for i, c in enumerate(calls or [])]}

    def text(self, system: str, prompt: str, *, level: str = NORMAL, job: str = "",
             claude_kw: dict | None = None, **kw) -> str:
        msgs = [{"role": "system", "content": system}, {"role": "user", "content": prompt}]
        strong = lambda: self.claude().complete(msgs, None, timeout=kw.get("timeout"), **(claude_kw or {}))
        reply = self.turn(system, [{"role": "user", "text": prompt}], None, level=level, job=job,
                          claude=strong, **kw)
        return reply["text"].strip()


def schema_openai(decls: list[dict] | None) -> list[dict] | None:
    if not decls:
        return None
    from providers import schema

    return schema.to_openai(decls)


def parse_json(text: str):
    text = str(text or "").strip()
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    start = min([i for i in (text.find("{"), text.find("[")) if i >= 0] or [-1])
    if start < 0:
        return None
    for end in range(len(text), start, -1):
        if text[end - 1] not in "}]":
            continue
        try:
            return json.loads(text[start:end])
        except ValueError:
            continue
    return None


def rows(limit: int = 4) -> list[list]:
    cfg = settings()
    snap = TRACKER.snapshot()
    busy = {b["rung"]: b for b in snap["busy"]}
    order = [r for r in dict.fromkeys((cfg.get("order") or []) + list(CHEAP)) if r in CHEAP]
    names = order + ["claude"]
    if "manus" in busy or configured("manus", cfg, probe=False):
        names.insert(len(order), "manus")
    shown = [n for n in names if n in busy]
    for n in names:
        if len(shown) >= limit:
            break
        if n not in shown:
            shown.append(n)
    shown.sort(key=names.index)
    out = []
    for n in shown[:limit]:
        if n in busy:
            job = str(busy[n].get("job") or "").upper()
            out.append([TITLES[n], job[:24], 1, "WORKING", True])
            continue
        if n == "claude" and not cooling(n):
            mode = str(cfg.get("claude") or "hard").lower()
            ready = mode != "never"
            out.append([TITLES[n], "HARD TASKS ONLY" if mode == "hard" else mode.upper(), .5 if ready else 0,
                        "RESERVE" if ready else "OFF", False])
            continue
        if cooling(n):
            out.append([TITLES[n], "RESTING", .2, "COOLING", False])
            continue
        ok = configured(n, cfg, probe=False)
        sub = model_of(n, NORMAL, cfg, probe=False).upper() if n != "gemini" else "FIRST CHOICE"
        out.append([TITLES[n], sub[:24] if ok else "NOT SET UP", .8 if ok else 0, "READY" if ok else "OFF", False])
    return out


def mind() -> str:
    act = TRACKER.active()
    if act:
        return f"{TITLES.get(act['rung'], act['rung'].upper())} · {str(act.get('job') or 'WORKING').upper()[:18]}"
    last = TRACKER.last
    if last:
        return f"IDLE · LAST {TITLES.get(last['rung'], last['rung'].upper())}"
    return "IDLE · CHEAP FIRST"


def _hud(snap: dict) -> None:
    try:
        from core.hud_state import STATE

        STATE.update(models=rows())
        sats = STATE.get("sats")
        if isinstance(sats, list):
            STATE.update(sats=[[s[0], mind()] if s and s[0] == "MIND" else s for s in sats])
    except Exception:
        pass


TRACKER.listeners.append(_hud)

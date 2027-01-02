from __future__ import annotations

import inspect
import json
import os
import re
import subprocess
import sys
import threading
import time
import unicodedata
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

import yaml

ROOT = Path(__file__).resolve().parent.parent
HOME = Path.home() / ".vortis"
LEDGER = HOME / "duet_ledger.json"
KEYS_FILE = HOME / "cloud-keys.env"
ENV_FILES = (ROOT / ".env", KEYS_FILE)

OUTBOX = "to-duet"
INBOX = "duet-output"
LOG_DIR = "vortis-log"
DONE = "done"

POLL_SECONDS = 60
FAST_POLL_SECONDS = 10
FAST_FOR_SECONDS = 20 * 60
SETTLE_SECONDS = 10
CLOCK_SLACK = timedelta(minutes=5)
MAX_FILE_BYTES = 400_000
MAX_WRITE_BYTES = 200_000
MAX_STEPS = 20
LOG_BUFFER = 500

TYPES = {"request", "result", "scan", "action", "action_result", "log", "ping", "message_draft", "agenda", "social_draft", "pregled"}
RESULT_TYPES = {"result", "report"}
PRIORITIES = {"high", "normal", "low"}
DRAFT_TEXT_LIMIT = 4000
ALLOWED_TARGETS = {"local"}
ALLOWED_OPS = {
    "write_file": {"op", "path", "content", "overwrite"},
    "replace_text": {"op", "path", "old", "new"},
    "show_card": {"op", "title", "body"},
    "notify": {"op", "text", "priority"},
    "srs_add": {"op", "front", "back", "deck"},
    "run_check": {"op", "check", "path"},
}
CHECK_COMMANDS = {
    "pytest": [sys.executable, "-m", "pytest", "-q", "-x", "--no-header", "-p", "no:cacheprovider"],
}
CHECK_TIMEOUT = 300
CHECK_TAIL = 12
CARD_BODY_LIMIT = 20_000
PATH_OPS = {"write_file", "replace_text"}
FORBIDDEN_PARTS = {".git", ".env", ".ssh"}
ACTION_SECTION = "tacno sta uraditi"
REPROMPT_SECONDS = 600.0
GATE_TITLE = "DUET AKCIJA"
GATE_LINES = 10

Notify = Callable[[str, str], None]
Sink = Callable[..., None]

_sinks: dict[str, Sink | None] = {"card": None, "notify": None}

_lock = threading.RLock()
_pending_log: deque = deque(maxlen=LOG_BUFFER)
_warned: set = set()
_bad_files: set = set()
_gates: dict = {}
_fast_until = 0.0


class DuetUnavailable(Exception):
    pass


def _log(message: str) -> None:
    print(f"[Duet] {message}")


def _warn_once(key: str, message: str) -> None:
    if key not in _warned:
        _warned.add(key)
        _log(message)


def _read_env_value(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if value:
        return value
    for path in ENV_FILES:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except OSError:
            continue
        for line in lines:
            key, sep, raw = line.partition("=")
            if sep and key.strip() == name:
                return raw.strip().strip('"').strip("'")
    return ""


def duet_dir() -> Path | None:
    raw = _read_env_value("DUET_DIR")
    return Path(raw).expanduser() if raw else None


def _folder(name: str) -> Path:
    base = duet_dir()
    if base is None:
        raise DuetUnavailable("DUET_DIR is not set")
    if not base.is_dir():
        raise DuetUnavailable(f"{base} is not reachable")
    path = base / name
    try:
        path.mkdir(exist_ok=True)
    except OSError as e:
        raise DuetUnavailable(f"{path}: {e}") from e
    return path


def available() -> bool:
    try:
        _folder(OUTBOX)
        return True
    except DuetUnavailable:
        return False


def _now() -> datetime:
    return datetime.now().astimezone().replace(microsecond=0)


def aware(value, default_tz=None) -> datetime | None:
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str) and value.strip():
        try:
            moment = datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=default_tz) if default_tz else moment.astimezone()
    return moment


def slug(text: str, limit: int = 40) -> str:
    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    plain = re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")
    return plain[:limit].strip("-") or "item"


def _scalar(value) -> str:
    text = str(value)
    if re.fullmatch(r"[A-Za-z0-9_\-.+:]+", text) and not re.fullmatch(r"(true|false|null|yes|no|on|off|~|[\d.+-]+)", text, re.I):
        return text
    return json.dumps(text, ensure_ascii=False)


def build_document(meta: dict, body: str) -> str:
    lines = ["---"]
    for key, value in meta.items():
        if value is None or value == "":
            continue
        lines.append(f"{key}: {_scalar(value)}")
    lines.append("---")
    return "\n".join(lines) + "\n\n" + str(body or "").strip() + "\n"


def parse_document(text: str) -> tuple[dict, str]:
    text = text.lstrip("﻿")
    if not text.startswith("---"):
        raise ValueError("no front matter")
    parts = re.split(r"^---[ \t]*$", text, maxsplit=2, flags=re.M)
    if len(parts) < 3 or parts[0].strip():
        raise ValueError("front matter is not closed")
    try:
        meta = yaml.safe_load(parts[1])
    except yaml.YAMLError as e:
        raise ValueError(f"front matter is not valid YAML: {e}") from e
    if not isinstance(meta, dict):
        raise ValueError("front matter is not a mapping")
    return meta, parts[2].strip()


def decode_text(data: bytes) -> str:
    if data.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = data.decode("utf-16")
    else:
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = data.decode("cp1250")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def read_text(path: Path) -> str:
    return decode_text(path.read_bytes())


def atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except OSError:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise


def _ledger() -> dict:
    try:
        data = json.loads(LEDGER.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    for key in ("sent", "actions", "pending"):
        if not isinstance(data.get(key), dict):
            data[key] = {}
    return data


def _save_ledger(data: dict) -> None:
    try:
        LEDGER.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(LEDGER, json.dumps(data, ensure_ascii=False, indent=1))
    except OSError as e:
        _warn_once("ledger", f"ledger not saved: {e}")


def _unique_id(folder: Path, base: str) -> str:
    candidate, n = base, 2
    while (folder / f"{candidate}.md").exists():
        candidate, n = f"{base}-{n}", n + 1
    return candidate


def _flush_pending() -> int:
    with _lock:
        data = _ledger()
        if not data["pending"]:
            return 0
        try:
            folder = _folder(OUTBOX)
        except DuetUnavailable:
            return 0
        sent = 0
        for item_id, text in list(data["pending"].items()):
            try:
                atomic_write(folder / f"{item_id}.md", text)
            except OSError as e:
                _warn_once("flush", f"outbox write failed, will retry: {e}")
                break
            data["pending"].pop(item_id)
            if item_id in data["sent"]:
                data["sent"][item_id]["status"] = "sent"
            sent += 1
        _save_ledger(data)
        return sent


def send_to_duet(type: str, title: str, body: str, priority: str = "normal",
                 deadline=None, reply_to: str | None = None,
                 extra: dict | None = None, now: datetime | None = None) -> str:
    if type not in TYPES | {"bug_report"}:
        raise ValueError(f"unknown type: {type}")
    if priority not in PRIORITIES:
        raise ValueError(f"unknown priority: {priority}")
    moment = now or _now()
    with _lock:
        data = _ledger()
        taken = set(data["sent"]) | set(data["pending"])
        base = f"{moment:%Y%m%d-%H%M}_{slug(title)}"
        try:
            base = _unique_id(_folder(OUTBOX), base)
        except DuetUnavailable:
            pass
        item_id, n = base, 2
        while item_id in taken:
            item_id, n = f"{base}-{n}", n + 1
        meta = {
            "id": item_id,
            "from": "vortis",
            "type": type,
            "priority": priority,
            "created": moment.isoformat(),
            "reply_to": reply_to,
            "deadline": deadline.isoformat() if isinstance(deadline, datetime) else deadline,
        }
        meta.update(extra or {})
        text = build_document(meta, body)
        data["sent"][item_id] = {"time": moment.isoformat(), "type": type, "status": "pending"}
        data["pending"][item_id] = text
        _save_ledger(data)
    _flush_pending()
    return item_id


def ping() -> str:
    return send_to_duet("ping", "ping", "Connection test from Vortis.")


def _log_path(now: datetime) -> Path:
    return _folder(LOG_DIR) / f"{now:%Y%m%d}-2030_dnevni.md"


def log_event(kind: str, text: str, now: datetime | None = None) -> None:
    moment = now or _now()
    line = f"- {moment:%H:%M:%S} {kind}: {' '.join(str(text).split())[:300]}"
    with _lock:
        _pending_log.append((moment, line))
        flush_log()


def flush_log() -> None:
    with _lock:
        while _pending_log:
            moment, line = _pending_log[0]
            try:
                path = _log_path(moment)
                if path.exists():
                    with open(path, "a", encoding="utf-8", newline="\n") as handle:
                        handle.write(line + "\n")
                else:
                    meta = {
                        "id": f"{moment:%Y%m%d}-2030_dnevni",
                        "from": "vortis",
                        "type": "log",
                        "priority": "low",
                        "created": moment.isoformat(),
                    }
                    atomic_write(path, build_document(meta, "# Vortis daily log\n\n" + line))
            except (DuetUnavailable, OSError) as e:
                _warn_once("log", f"daily log deferred: {e}")
                return
            _pending_log.popleft()


def _move_to_done(path: Path, done: Path) -> None:
    target = done / path.name
    if target.exists():
        target = done / f"{path.stem}.{int(time.time())}{path.suffix}"
    os.replace(path, target)


def _heading(body: str) -> str:
    for line in body.splitlines():
        if line.strip():
            return line.strip().lstrip("#").strip()
    return ""


def result_info(meta: dict, body: str, priority: str) -> dict:
    title = meta.get("title") if isinstance(meta.get("title"), str) else ""
    speak = meta.get("speak")
    return {
        "type": meta.get("type"),
        "id": meta.get("id") if isinstance(meta.get("id"), str) else "",
        "title": (title or _heading(body) or str(meta.get("type", "Duet")))[:120],
        "body": body,
        "priority": priority,
        "speak": speak.strip() if isinstance(speak, str) and speak.strip() else "",
        "routine": meta.get("routine").strip() if isinstance(meta.get("routine"), str) else "",
        "meta": dict(meta) if meta.get("type") == "pregled" else None,
    }


def _call_notify(notify: Notify, priority: str, text: str, info: dict) -> None:
    try:
        params = inspect.signature(notify).parameters.values()
        slots = [p for p in params if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)]
        rich = len(slots) >= 3
    except (TypeError, ValueError):
        rich = False
    if rich:
        notify(priority, text, info)
    else:
        notify(priority, text)


def recent_results(limit: int = 3, today_only: bool = False) -> list[dict]:
    try:
        done = _folder(DONE)
        files = list(done.glob("*.md"))
    except (DuetUnavailable, OSError):
        return []
    today = _now().date()
    items = []
    for path in files:
        try:
            if path.stat().st_size > MAX_FILE_BYTES:
                continue
            meta, body = parse_document(read_text(path))
            if meta.get("type") not in RESULT_TYPES:
                continue
            when = aware(meta.get("created")) or datetime.fromtimestamp(path.stat().st_mtime).astimezone()
        except (OSError, ValueError, UnicodeDecodeError):
            continue
        if today_only and when.astimezone().date() != today:
            continue
        priority = meta.get("priority") if meta.get("priority") in PRIORITIES else "normal"
        info = result_info(meta, body, priority)
        info["when"] = when
        info["brief"] = meta.get("brief") is True or "jutarnji" in info["id"].lower()
        items.append(info)
    items.sort(key=lambda i: i["when"], reverse=True)
    return items[:limit]


def spoken_text(info: dict, limit: int = 320) -> str:
    if info.get("speak"):
        return info["speak"][:limit]
    try:
        from core import reports

        text = reports.spoken(info.get("body", ""), limit)
    except Exception:
        text = ""
    return (text or info.get("title", ""))[:limit]


def morning_result() -> dict | None:
    for info in recent_results(limit=20, today_only=True):
        if info["brief"]:
            return info
    return None


def tldr(meta: dict, body: str) -> str:
    title = _heading(body)
    kind = meta.get("type", "?")
    return f"{kind}: {title}"[:240]


def _normalise(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", plain.lower()).strip()


def extract_steps(body: str) -> list:
    sections = re.split(r"^##\s+", body, flags=re.M)
    for section in sections[1:]:
        heading, _, rest = section.partition("\n")
        if _normalise(heading) != ACTION_SECTION:
            continue
        match = re.search(r"```[ \t]*(?:ya?ml)?[ \t]*\n(.*?)\n```", rest, flags=re.S)
        if not match:
            raise ValueError("no fenced steps block under the action section")
        try:
            parsed = yaml.safe_load(match.group(1))
        except yaml.YAMLError as e:
            raise ValueError(f"steps are not valid YAML: {e}") from e
        steps = parsed.get("steps") if isinstance(parsed, dict) else parsed
        if not isinstance(steps, list) or not steps:
            raise ValueError("steps must be a non-empty list")
        return steps
    raise ValueError("no action section")


def local_roots() -> list[Path]:
    raw = _read_env_value("DUET_LOCAL_ROOTS")
    if raw:
        roots = [Path(p).expanduser() for p in raw.split(os.pathsep) if p.strip()]
    else:
        roots = [HOME / "duet-local"]
    return [r.resolve() for r in roots]


def check_roots() -> list[Path]:
    raw = _read_env_value("DUET_CHECK_ROOTS")
    if not raw:
        return []
    return [Path(p).expanduser().resolve() for p in raw.split(os.pathsep) if p.strip()]


def _overlaps(a: Path, b: Path) -> bool:
    return a == b or a in b.parents or b in a.parents


def _guard_checks(plan: list[dict], roots: list[Path]) -> None:
    written = [step["path"] for step in plan if step["op"] in PATH_OPS]
    for step in plan:
        if step["op"] != "run_check":
            continue
        target = step["path"]
        if any(_overlaps(target, root) for root in roots):
            raise ValueError(f"run_check target is inside a writable folder: {target.name}")
        if any(_overlaps(target, path) for path in written):
            raise ValueError(f"run_check target was written by the same action: {target.name}")


def _safe_path(raw, roots: list[Path]) -> Path:
    if not isinstance(raw, str) or not raw.strip() or "\x00" in raw:
        raise ValueError("path is missing")
    candidate = Path(raw).expanduser()
    if not candidate.is_absolute():
        candidate = roots[0] / candidate
    if any(part == ".." for part in candidate.parts):
        raise ValueError(f"path escapes with '..': {raw}")
    resolved = candidate.resolve()
    if any(part.lower() in FORBIDDEN_PARTS for part in resolved.parts):
        raise ValueError(f"path is protected: {raw}")
    if not any(resolved == root or root in resolved.parents for root in roots):
        raise ValueError(f"path is outside the allowed folders: {raw}")
    return resolved


def bind_sinks(card: Sink | None = None, notify: Sink | None = None) -> None:
    _sinks["card"], _sinks["notify"] = card, notify


def _text(index: int, step: dict, key: str, limit: int, required: bool = True) -> str:
    value = step.get(key)
    if value is None and not required:
        return ""
    if not isinstance(value, str) or "\x00" in value:
        raise ValueError(f"step {index}: {key} must be text")
    value = value.strip()
    if required and not value:
        raise ValueError(f"step {index}: {key} must not be empty")
    if len(value) > limit:
        raise ValueError(f"step {index}: {key} is too long")
    return value


def _validate_effect(index: int, op: str, step: dict, roots: list[Path]) -> dict:
    if op == "show_card":
        return {"op": op, "title": _text(index, step, "title", 120),
                "body": _text(index, step, "body", CARD_BODY_LIMIT)}
    if op == "notify":
        priority = step.get("priority", "normal")
        if priority not in PRIORITIES:
            raise ValueError(f"step {index}: unknown priority")
        return {"op": op, "text": _text(index, step, "text", 500), "priority": priority}
    if op == "srs_add":
        return {"op": op, "front": _text(index, step, "front", 500),
                "back": _text(index, step, "back", 2000),
                "deck": _text(index, step, "deck", 40, required=False) or "general"}
    check = step.get("check")
    if not isinstance(check, str) or check not in CHECK_COMMANDS:
        raise ValueError(f"step {index}: check not allowed: {check}")
    allowed = check_roots()
    if not allowed:
        raise ValueError(f"step {index}: run_check is disabled, DUET_CHECK_ROOTS is not set")
    path = _safe_path(step.get("path"), allowed)
    if not path.exists():
        raise ValueError(f"step {index}: path does not exist: {path.name}")
    return {"op": op, "check": check, "path": path}


def validate_steps(steps: list, roots: list[Path]) -> list[dict]:
    if len(steps) > MAX_STEPS:
        raise ValueError("too many steps")
    plan = []
    for index, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise ValueError(f"step {index} is not a mapping")
        op = step.get("op")
        if op not in ALLOWED_OPS:
            raise ValueError(f"step {index}: operation not allowed: {op}")
        extra = set(step) - ALLOWED_OPS[op]
        if extra:
            raise ValueError(f"step {index}: unknown fields {sorted(extra)}")
        if op not in PATH_OPS:
            plan.append(_validate_effect(index, op, step, roots))
            continue
        path = _safe_path(step.get("path"), roots)
        if op == "write_file":
            content = step.get("content")
            if not isinstance(content, str):
                raise ValueError(f"step {index}: content must be text")
            if len(content.encode("utf-8")) > MAX_WRITE_BYTES:
                raise ValueError(f"step {index}: content too large")
            overwrite = step.get("overwrite", False)
            if overwrite is not True and overwrite is not False:
                raise ValueError(f"step {index}: overwrite must be true or false")
            if path.exists() and not overwrite:
                raise ValueError(f"step {index}: file already exists: {path.name}")
            if path.exists() and not path.is_file():
                raise ValueError(f"step {index}: not a file: {path.name}")
            plan.append({"op": op, "path": path, "content": content})
        else:
            old, new = step.get("old"), step.get("new")
            if not isinstance(old, str) or not old or not isinstance(new, str):
                raise ValueError(f"step {index}: old and new must be text")
            if not path.is_file():
                raise ValueError(f"step {index}: file does not exist: {path.name}")
            if path.read_text(encoding="utf-8").count(old) != 1:
                raise ValueError(f"step {index}: old text must match exactly once")
            plan.append({"op": op, "path": path, "old": old, "new": new})
    _guard_checks(plan, roots)
    return plan


def _run_check(step: dict) -> str:
    path = step["path"]
    cwd = path if path.is_dir() else path.parent
    command = list(CHECK_COMMANDS[step["check"]]) + [f"--confcutdir={cwd}", str(path)]
    try:
        done = subprocess.run(command, cwd=str(cwd), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=CHECK_TIMEOUT, shell=False)
    except subprocess.TimeoutExpired:
        return f"{step['check']} timed out after {CHECK_TIMEOUT}s"
    except OSError as e:
        return f"{step['check']} could not start: {e}"
    lines = [ln for ln in (done.stdout or "").splitlines() if ln.strip()]
    tail = " | ".join(lines[-CHECK_TAIL:]) if lines else (done.stderr or "").strip()[-300:]
    verdict = "passed" if done.returncode == 0 else f"failed (exit {done.returncode})"
    return f"{step['check']} {verdict}: {tail}"[:1500]


def _apply_effect(step: dict) -> str:
    op = step["op"]
    if op == "run_check":
        return _run_check(step)
    if op == "srs_add":
        from core import srs

        card = srs.add(step["front"], step["back"], step["deck"])
        return f"added study card {card['id']} to {card.get('deck', 'general')}"
    sink = _sinks["card" if op == "show_card" else "notify"]
    if sink is None:
        return f"{op} skipped: no display attached"
    if op == "show_card":
        sink(step["title"], step["body"])
        return f"showed card {step['title']}"
    sink(step["text"], step["priority"])
    return "notified the user"


def _apply(step: dict) -> str:
    if step["op"] not in PATH_OPS:
        return _apply_effect(step)
    path = step["path"]
    if step["op"] == "write_file":
        path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(path, step["content"])
        return f"wrote {path}"
    text = path.read_text(encoding="utf-8")
    atomic_write(path, text.replace(step["old"], step["new"], 1))
    return f"edited {path}"


def check_action(meta: dict, now: datetime, ledger: dict) -> str | None:
    if meta.get("type") != "action":
        return "not an action"
    if meta.get("from") != "duet":
        return "sender is not duet"
    item_id = meta.get("id")
    if not isinstance(item_id, str) or not item_id.strip():
        return "action has no id"
    if item_id in ledger["actions"]:
        return "action id was already handled"
    if meta.get("target") not in ALLOWED_TARGETS:
        return f"target not supported: {meta.get('target')}"
    if str(meta.get("approved_by", "")).strip().lower() != "milos":
        return "no approval from milos"
    text = meta.get("approval_text")
    if not isinstance(text, str) or not text.strip():
        return "approval text is missing"
    approved = aware(meta.get("approved_at"))
    if approved is None:
        return "approval time is missing or invalid"
    if approved > now + CLOCK_SLACK:
        return "approval time is in the future"
    expires = aware(meta.get("expires"))
    if expires is None:
        return "expiry is missing or invalid"
    if expires <= now:
        return "action has expired"
    if expires <= approved:
        return "expiry is before approval"
    return None


def run_action(meta: dict, body: str, now: datetime | None = None) -> dict:
    moment = now or _now()
    with _lock:
        ledger = _ledger()
        reason = check_action(meta, moment, ledger)
        if reason:
            return {"status": "rejected", "reason": reason, "proof": []}
        item_id = meta["id"]
        try:
            plan = validate_steps(extract_steps(body), local_roots())
        except (ValueError, OSError) as e:
            ledger["actions"][item_id] = {"time": moment.isoformat(), "status": "blocked"}
            _save_ledger(ledger)
            return {"status": "blocked", "reason": str(e), "proof": []}
        ledger["actions"][item_id] = {"time": moment.isoformat(), "status": "running"}
        _save_ledger(ledger)
        proof: list[str] = []
        status, reason = "done", "all steps completed"
        for index, step in enumerate(plan, 1):
            try:
                proof.append(_apply(step))
            except (OSError, ValueError) as e:
                status = "partial" if proof else "blocked"
                reason = f"step {index} failed: {e}"
                break
        ledger = _ledger()
        ledger["actions"][item_id] = {"time": moment.isoformat(), "status": status}
        _save_ledger(ledger)
        return {"status": status, "reason": reason, "proof": proof}


def report_action(meta: dict, outcome: dict) -> str:
    lines = [f"# Result of {meta.get('id', 'unknown')}", "", f"status: {outcome['status']}", f"reason: {outcome['reason']}"]
    if outcome["proof"]:
        lines += ["", "## Proof"] + [f"- {p}" for p in outcome["proof"]]
    return send_to_duet(
        "action_result",
        f"result-{meta.get('id', 'unknown')}",
        "\n".join(lines),
        priority="high",
        reply_to=meta.get("id") if isinstance(meta.get("id"), str) else None,
        extra={"status": outcome["status"]},
    )


def _plain(text, limit: int = 60) -> str:
    return " ".join("".join(" " if unicodedata.category(c).startswith("C") else c
                            for c in str(text)).split())[:limit]


def describe_plan(plan: list[dict]) -> str:
    lines = []
    for index, step in enumerate(plan[:GATE_LINES], 1):
        op = step["op"]
        if op in PATH_OPS:
            target = str(step["path"])
        elif op == "run_check":
            target = f"{step['check']} {step['path']}"
        elif op == "show_card":
            target = step["title"]
        elif op == "notify":
            target = step["text"]
        else:
            target = step["front"]
        lines.append(f"{index}. {op}: {_plain(target, 120)}")
    if len(plan) > GATE_LINES:
        lines.append(f"... i još {len(plan) - GATE_LINES}")
    return "\n".join(lines)


def _speak_plan(plan: list[dict]) -> str:
    ops = ", ".join(dict.fromkeys(step["op"] for step in plan))
    return f"Ser, Duet traži akciju: {len(plan)} koraka ({ops}). Potvrdite na ekranu."


def _finish_gate(meta: dict, outcome: dict, path: Path, done: Path, notify: Notify | None) -> None:
    item_id = meta.get("id")
    try:
        report_action(meta, outcome)
        log_event("action", f"{item_id} {outcome['status']}: {outcome['reason']}")
        if notify:
            notify("high", f"action {item_id}: {outcome['status']}")
    finally:
        _move_to_done(path, done)
        with _lock:
            _gates.pop(item_id, None)


def _run_confirmed(meta: dict, body: str, path: Path, done: Path, notify: Notify | None) -> str:
    with _lock:
        gate = _gates.get(meta["id"])
        if gate is not None:
            gate["state"] = "running"
    outcome = run_action(meta, body)
    _finish_gate(meta, outcome, path, done, notify)
    return f"{outcome['status']}: {outcome['reason']}"


def _declined(meta: dict, path: Path, done: Path, notify: Notify | None) -> None:
    with _lock:
        gate = _gates.get(meta["id"])
        if gate is not None:
            gate["state"] = "running"
        ledger = _ledger()
        ledger["actions"][meta["id"]] = {"time": _now().isoformat(), "status": "declined"}
        _save_ledger(ledger)
    outcome = {"status": "declined", "reason": "the user declined on the screen", "proof": []}
    _finish_gate(meta, outcome, path, done, notify)


def gate_action(meta: dict, body: str, path: Path, done: Path,
                notify: Notify | None = None) -> dict | None:
    from core import confirm

    moment = _now()
    key = f"duet-action:{meta.get('id')}"
    with _lock:
        gate = _gates.get(str(meta.get("id")))
        if (gate is not None and gate["state"] == "running") or not path.exists():
            return None
        ledger = _ledger()
        reason = check_action(meta, moment, ledger)
        if reason:
            return {"status": "rejected", "reason": reason, "proof": []}
        item_id = meta["id"]
        try:
            plan = validate_steps(extract_steps(body), local_roots())
        except (ValueError, OSError) as e:
            ledger["actions"][item_id] = {"time": moment.isoformat(), "status": "blocked"}
            _save_ledger(ledger)
            return {"status": "blocked", "reason": str(e), "proof": []}
        if gate is not None:
            if confirm.pending_key() == key:
                return None
            if time.monotonic() - gate["asked"] < REPROMPT_SECONDS:
                return None
        shown = confirm.request(
            key, GATE_TITLE, f"{item_id}\n{describe_plan(plan)}",
            lambda: _run_confirmed(meta, body, path, done, notify),
            on_cancel=lambda: _declined(meta, path, done, notify))
        if not shown.startswith("[CONFIRMATION_PENDING]"):
            _warn_once(f"gate-{item_id}", f"action {item_id} is waiting, no confirmation shown")
            return None
        _gates[item_id] = {"asked": time.monotonic(), "state": "asked"}
    log_event("action", f"{item_id} waiting for confirmation")
    if notify:
        info = {"type": "action_request", "id": item_id, "title": GATE_TITLE,
                "body": describe_plan(plan), "priority": "high", "speak": _speak_plan(plan)}
        _call_notify(notify, "high", f"{GATE_TITLE}: {item_id}", info)
    return None


def handle_draft(meta: dict, body: str) -> dict | None:
    from core import outbox

    fields = {}
    for key in ("platform", "to", "subject"):
        value = meta.get(key)
        fields[key] = value.strip() if isinstance(value, str) else ""
    text = meta.get("text") if isinstance(meta.get("text"), str) else body
    fields["text"] = text.strip()[:DRAFT_TEXT_LIMIT]
    for key in ("platform", "to", "text"):
        if not fields[key]:
            raise ValueError(f"message_draft needs '{key}'")
    result = outbox.propose(fields["platform"], fields["to"], fields["text"],
                            fields["subject"], origin="duet", replace=False)
    if "another draft is already waiting" in result or "interface is not available" in result:
        return None
    draft = outbox.pending()
    if draft is None:
        return {
            "type": "message_draft",
            "id": meta.get("id") if isinstance(meta.get("id"), str) else "",
            "title": f"Nacrt poruke za {fields['to']} nije prikazan",
            "body": result,
            "priority": "high",
            "speak": "",
            "result": result,
        }
    return {
        "type": "message_draft",
        "id": meta.get("id") if isinstance(meta.get("id"), str) else "",
        "title": f"Nacrt poruke za {fields['to']}",
        "body": fields["text"],
        "priority": "high",
        "speak": outbox.question(draft),
        "result": result,
    }


def handle_social(meta: dict, body: str = "") -> dict:
    from core import social_queue

    item = social_queue.ingest(meta, body)
    label = social_queue.PLATFORMS[social_queue.platform_of(meta.get("platform"))]["label"]
    title = (f"Nacrt objave za {label} je u redu čekanja" if item
             else f"Nacrt objave za {label} je već primljen")
    return {"type": "social_draft", "id": meta.get("id") if isinstance(meta.get("id"), str) else "",
            "title": title, "body": "", "priority": "low", "speak": ""}


AGENDA_KEYS = ("events", "todoist_due", "days")
FENCE = re.compile(r"```(?:ya?ml|json)?\s*\n(.*?)```", re.S)


def agenda_meta(meta: dict, body: str = "") -> dict:
    if any(meta.get(k) for k in AGENDA_KEYS):
        return meta
    merged = dict(meta)
    for block in FENCE.findall(body or "") or [body or ""]:
        try:
            data = yaml.safe_load(block)
        except yaml.YAMLError as exc:
            _log(f"agenda body not readable: {exc}")
            continue
        if isinstance(data, dict) and any(k in data for k in AGENDA_KEYS):
            for key in AGENDA_KEYS:
                if data.get(key):
                    merged[key] = data[key]
            if not merged.get("date") and data.get("date"):
                merged["date"] = data["date"]
            break
    return merged


def handle_agenda(meta: dict, body: str = "") -> dict:
    from core import agenda

    entries = agenda.store_days(agenda_meta(meta, body))
    entry = entries[0]
    extra = f" Dana u fajlu: {len(entries)}." if len(entries) > 1 else ""
    return {"type": "agenda", "id": meta.get("id") if isinstance(meta.get("id"), str) else "",
            "title": f"Dnevni plan {entry['date']}", "body": agenda.card_text(entry) + extra,
            "priority": "low", "speak": ""}


def process_file(path: Path, done: Path, notify: Notify | None = None) -> bool:
    try:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("file too large")
        meta, body = parse_document(read_text(path))
        kind = meta.get("type")
        if kind not in TYPES:
            raise ValueError(f"unknown type: {kind}")
        if kind == "pregled" and meta.get("from") != "duet":
            raise ValueError("pregled is accepted only from duet")
    except (OSError, ValueError, UnicodeDecodeError) as e:
        if path.name not in _bad_files:
            _bad_files.add(path.name)
            _log(f"skipped {path.name}: {e}")
            log_event("skipped", f"{path.name}: {e}")
        return False
    if kind == "message_draft":
        try:
            info = handle_draft(meta, body)
        except ValueError as e:
            if path.name not in _bad_files:
                _bad_files.add(path.name)
                _log(f"skipped {path.name}: {e}")
                log_event("skipped", f"{path.name}: {e}")
            return False
        if info is None:
            return False
        log_event("draft", f"{meta.get('id', path.stem)} waiting for confirmation")
        if notify:
            _call_notify(notify, "high", info["title"], info)
    elif kind == "social_draft":
        try:
            info = handle_social(meta, body)
        except ValueError as e:
            if path.name not in _bad_files:
                _bad_files.add(path.name)
                _log(f"skipped {path.name}: {e}")
                log_event("skipped", f"{path.name}: {e}")
            return False
        log_event("social_draft", info["title"])
        if notify:
            _call_notify(notify, "low", info["title"], info)
    elif kind == "agenda":
        try:
            info = handle_agenda(meta, body)
        except ValueError as e:
            if path.name not in _bad_files:
                _bad_files.add(path.name)
                _log(f"skipped {path.name}: {e}")
                log_event("skipped", f"{path.name}: {e}")
            return False
        log_event("agenda", f"{info['title']} stored")
        if notify:
            _call_notify(notify, "low", info["title"], info)
    elif kind == "action":
        outcome = gate_action(meta, body, path, done, notify)
        if outcome is None:
            return False
        report_action(meta, outcome)
        log_event("action", f"{meta.get('id')} {outcome['status']}: {outcome['reason']}")
        if notify:
            notify("high", f"action {meta.get('id')}: {outcome['status']}")
    else:
        reply_to = meta.get("reply_to")
        if isinstance(reply_to, str):
            with _lock:
                ledger = _ledger()
                if reply_to in ledger["sent"]:
                    ledger["sent"][reply_to]["status"] = "answered"
                    _save_ledger(ledger)
        priority = meta.get("priority") if meta.get("priority") in PRIORITIES else "normal"
        log_event("received", f"{kind} {meta.get('id', path.stem)}")
        if notify:
            _call_notify(notify, priority, tldr(meta, body), result_info(meta, body, priority))
    try:
        from core import duet_status

        duet_status.record(meta, path)
    except Exception as e:
        _log(f"last answer not recorded: {e!r}")
    _move_to_done(path, done)
    _bad_files.discard(path.name)
    return True


def poll_once(notify: Notify | None = None, now: float | None = None) -> int:
    _flush_pending()
    flush_log()
    try:
        inbox = _folder(INBOX)
        done = _folder(DONE)
    except DuetUnavailable as e:
        _warn_once("down", f"Duet folder unavailable, retrying: {e}")
        return 0
    _warned.discard("down")
    clock = time.time() if now is None else now
    handled = 0
    try:
        entries = sorted(inbox.iterdir())
    except OSError as e:
        _warn_once("list", f"cannot list {inbox}: {e}")
        return 0
    for path in entries:
        if path.suffix.lower() != ".md" or path.name.startswith("."):
            continue
        try:
            if clock - path.stat().st_mtime < SETTLE_SECONDS:
                continue
        except OSError:
            continue
        try:
            if process_file(path, done, notify):
                handled += 1
        except Exception as e:
            _log(f"error on {path.name}: {e!r}")
    return handled


def expect_answer() -> None:
    """Look at the inbox more often for a while: the cloud was just woken."""
    global _fast_until
    _fast_until = time.monotonic() + FAST_FOR_SECONDS


class Poller:
    def __init__(self, notify: Notify | None = None, interval: float = POLL_SECONDS):
        self.notify = notify
        self.interval = interval
        self.stop_event = threading.Event()
        self.thread: threading.Thread | None = None

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._run, name="duet-poller", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stop_event.set()

    def _run(self) -> None:
        while not self.stop_event.is_set():
            try:
                poll_once(self.notify)
            except Exception as e:
                _log(f"poll failed: {e!r}")
            try:
                from core import duet_selftest

                duet_selftest.check()
            except Exception as e:
                _log(f"self-test check failed: {e!r}")
            fast = time.monotonic() < _fast_until
            self.stop_event.wait(min(self.interval, FAST_POLL_SECONDS) if fast else self.interval)


_poller: Poller | None = None


def poller_alive() -> bool:
    thread = _poller.thread if _poller else None
    return bool(thread and thread.is_alive())


def start(notify: Notify | None = None, interval: float = POLL_SECONDS) -> Poller | None:
    global _poller
    if duet_dir() is None:
        return None
    poller = Poller(notify, interval)
    poller.start()
    _poller = poller
    return poller


def cli(argv: list[str]) -> int:
    command = (argv[0] if argv else "").lower().lstrip("-/")
    if command != "duet-ping":
        print("usage: vortis duet-ping")
        return 2
    item_id = ping()
    if available() and not _ledger()["pending"]:
        print(f"ping written: {item_id}")
        return 0
    print(f"Duet folder unavailable, ping {item_id} queued")
    return 1


if __name__ == "__main__":
    sys.exit(cli(sys.argv[1:]))

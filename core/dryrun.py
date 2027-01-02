from __future__ import annotations

import threading
import time

NOTE = "Proba: radnja je samo zabeležena, ništa nije izvršeno."

READS = {
    "system_status": None,
    "recall_memory": None,
    "weather_report": None,
    "web_search": None,
    "capabilities": None,
    "claude_usage": None,
    "duet_inbox": None,
    "github_inbox": None,
    "repo_check": ("", "scan"),
    "needs_reply": None,
    "routine_answers": None,
    "recall": None,
    "background_tasks": ("list", "status", "result", "agents"),
    "task_control": ("", "list", "status"),
    "routines": ("list",),
    "manage_monitor": ("list",),
    "window_control": ("list", "check"),
    "computer_settings": ("battery", "battery_status"),
    "file_controller": ("list", "find", "largest", "disk_usage", "info"),
    "sensors": ("list",),
    "session_rules": ("list",),
    "market": ("account", "auto_status", "ideas"),
    "optimizer": ("status", "report"),
    "health_log": ("today", "goal"),
    "shopping_list": ("list", "spent"),
    "pomodoro": ("status",),
    "work_mode": ("status",),
    "evening_report": None,
    "reports": ("", "read", "list"),
    "away_mode": ("status",),
    "face_lock": ("status",),
    "lock_vortis": ("status",),
    "phone_link": ("status",),
    "read_aloud": ("status",),
    "formula": ("", "command"),
}

_lock = threading.Lock()
_active = False
_calls: list[dict] = []


def is_read(name: str, args: dict | None = None) -> bool:
    if name not in READS:
        return False
    allowed = READS[name]
    if allowed is None:
        return True
    args = args or {}
    action = str(args.get("action") or args.get("mode") or "").strip().lower()
    if action not in allowed:
        return False
    if name == "formula":
        from core.formula import voice

        return voice.parse(str(args.get("text") or "")).get("op") in (
            "calc", "sheet", "check", "explain", "view", "scenario", "event", "compare", "unknown")
    return True


def active() -> bool:
    return _active


def start() -> None:
    global _active
    with _lock:
        _calls.clear()
        _active = True


def stop() -> None:
    global _active
    with _lock:
        _active = False


def note(name: str, args: dict | None = None, executed: bool = False) -> None:
    with _lock:
        _calls.append({"name": name, "args": dict(args or {}), "executed": executed, "at": time.monotonic()})


def take() -> list[dict]:
    with _lock:
        out = list(_calls)
        _calls.clear()
        return out


def blocks(name: str, args: dict | None = None) -> bool:
    if not _active:
        return False
    allowed = is_read(name, args)
    note(name, args, executed=allowed)
    return not allowed

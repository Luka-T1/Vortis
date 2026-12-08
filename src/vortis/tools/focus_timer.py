"""Pomodoro-style focus blocks that survive restarts."""

from __future__ import annotations

import json
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from vortis.core.registry import ToolRegistry
from vortis.core.types import ToolResult
from vortis.tools._stubs import BaseTool, ToolSpec

_LOCK = threading.Lock()
_ACTIONS = ("start", "status", "stop", "today")
DEFAULT_MINUTES = 25
MAX_MINUTES = 240


def _default_path() -> Path:
    from vortis.core.config import get_data_dir

    return get_data_dir() / "focus.json"


def _day(ts: float) -> str:
    return datetime.fromtimestamp(ts).strftime("%Y-%m-%d")


class FocusTimer:
    """One running block at a time plus a per-day log of focused minutes."""

    def __init__(self, path: Optional[Path] = None, clock=time.time) -> None:
        self.path = Path(path) if path else _default_path()
        self._clock = clock

    def _load(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict):
            data = {}
        current = data.get("current") if isinstance(data.get("current"), dict) else None
        log = data.get("log") if isinstance(data.get("log"), dict) else {}
        return {"current": current, "log": log}

    def _save(self, data: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
        tmp.replace(self.path)

    @staticmethod
    def _credit(data: Dict[str, Any], start: float, end: float) -> float:
        minutes = max(0.0, (end - start) / 60)
        day = _day(start)
        data["log"][day] = round(float(data["log"].get(day, 0)) + minutes, 2)
        return minutes

    def _settle(self, data: Dict[str, Any], now: float) -> bool:
        """Close a block whose time has run out. Returns True if it did."""
        cur = data["current"]
        if cur and now >= cur["ends"]:
            self._credit(data, cur["started"], cur["ends"])
            data["current"] = None
            return True
        return False

    def start(self, minutes: float = DEFAULT_MINUTES, label: str = "") -> Dict:
        if not 0 < minutes <= MAX_MINUTES:
            raise ValueError(f"A block lasts between 1 and {MAX_MINUTES} minutes.")
        now = self._clock()
        with _LOCK:
            data = self._load()
            self._settle(data, now)
            if data["current"]:
                raise ValueError("A focus block is already running.")
            data["current"] = {
                "started": now,
                "ends": now + minutes * 60,
                "label": label.strip(),
            }
            self._save(data)
            return dict(data["current"])

    def status(self) -> Optional[Dict[str, Any]]:
        now = self._clock()
        with _LOCK:
            data = self._load()
            if self._settle(data, now):
                self._save(data)
            cur = data["current"]
        if not cur:
            return None
        return {**cur, "remaining": cur["ends"] - now}

    def stop(self) -> float:
        """End the running block early and return the minutes it counted."""
        now = self._clock()
        with _LOCK:
            data = self._load()
            cur = data["current"]
            if not cur:
                return 0.0
            minutes = self._credit(data, cur["started"], min(now, cur["ends"]))
            data["current"] = None
            self._save(data)
            return minutes

    def today(self) -> float:
        now = self._clock()
        with _LOCK:
            data = self._load()
            if self._settle(data, now):
                self._save(data)
        return float(data["log"].get(_day(now), 0))


def _mins(value: float) -> str:
    return f"{int(round(value))} min"


@ToolRegistry.register("focus_timer")
class FocusTimerTool(BaseTool):
    """Start, check and stop focus blocks."""

    tool_id = "focus_timer"

    def __init__(self, timer: Optional[FocusTimer] = None) -> None:
        self._timer = timer

    @property
    def timer(self) -> FocusTimer:
        if self._timer is None:
            self._timer = FocusTimer()
        return self._timer

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="focus_timer",
            description=(
                "Pomodoro focus blocks. 'start' begins a block (default 25"
                " minutes, optional label); 'status' says how long is left;"
                " 'stop' ends it early; 'today' totals focused minutes today."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(_ACTIONS)},
                    "minutes": {"type": "number"},
                    "label": {"type": "string"},
                },
                "required": ["action"],
            },
            category="assistant",
        )

    def _result(self, text: str, success: bool = True) -> ToolResult:
        return ToolResult(tool_name="focus_timer", content=text, success=success)

    def execute(self, **params: Any) -> ToolResult:
        action = str(params.get("action") or "").strip().lower()
        timer = self.timer
        try:
            if action == "start":
                minutes = float(params.get("minutes") or DEFAULT_MINUTES)
                block = timer.start(minutes, str(params.get("label") or ""))
                what = f" on {block['label']}" if block["label"] else ""
                return self._result(f"Focus block{what} started: {_mins(minutes)}.")
            if action == "status":
                cur = timer.status()
                if not cur:
                    return self._result("No focus block is running.")
                return self._result(f"{_mins(cur['remaining'] / 60)} left.")
            if action == "stop":
                return self._result(f"Stopped after {_mins(timer.stop())}.")
            if action == "today":
                return self._result(f"Focused {_mins(timer.today())} today.")
        except (TypeError, ValueError) as exc:
            return self._result(str(exc), success=False)
        return self._result(
            f"Unknown action. Use one of: {', '.join(_ACTIONS)}.", success=False
        )


__all__ = ["FocusTimer", "FocusTimerTool"]

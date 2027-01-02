"""Pomodoro and focus mode: work and break phases, notifications held during work."""
from __future__ import annotations

import json
import threading
import time
from datetime import date
from pathlib import Path
from typing import Callable

from core import hold
from core.files import atomic_write

REASON = "focus"
LOG = Path.home() / ".vortis" / "focus_log.json"


class Pomodoro:
    def __init__(self, announce: Callable[[str], None] = print, clock=time.time,
                 log_path: Path | None = None, tick: float = 1.0):
        self.announce, self.clock, self.tick = announce, clock, tick
        self.log_path = Path(log_path or LOG)
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.state: dict | None = None

    def start(self, task: str = "", work: int = 25, short: int = 5, long: int = 15,
              cycles: int = 4, focus_only: bool = False) -> dict:
        work = max(1, min(180, int(work or 25)))
        with self._lock:
            self.state = {"task": " ".join(str(task or "").split())[:120], "work": work,
                          "short": max(1, int(short or 5)), "long": max(1, int(long or 15)),
                          "cycles": max(1, min(12, int(cycles or 4))), "round": 1,
                          "phase": "work", "ends": self.clock() + work * 60,
                          "focus_only": bool(focus_only)}
            hold.set_reason(REASON, True)
        self._ensure_thread()
        return self.status()

    def stop(self) -> dict | None:
        with self._lock:
            st, self.state = self.state, None
        hold.set_reason(REASON, False)
        return st

    def skip(self) -> dict:
        with self._lock:
            if self.state:
                self.state["ends"] = self.clock()
        self.step()
        return self.status()

    def status(self) -> dict:
        with self._lock:
            st = dict(self.state) if self.state else None
        if not st:
            return {"running": False, "today": self.done_today()}
        left = max(0, int(st["ends"] - self.clock()))
        return {"running": True, "phase": st["phase"], "round": st["round"], "cycles": st["cycles"],
                "task": st["task"], "left_min": left // 60, "left_sec": left % 60,
                "focus_only": st["focus_only"], "today": self.done_today()}

    def step(self) -> None:
        with self._lock:
            st = self.state
            if not st or self.clock() < st["ends"]:
                return
            if st["focus_only"]:
                self.state = None
                hold.set_reason(REASON, False)
                self._record(st)
                msg = self._with_held(f"Focus time is over after {st['work']} minutes.")
            elif st["phase"] == "work":
                self._record(st)
                last = st["round"] >= st["cycles"]
                rest = st["long"] if last else st["short"]
                st.update(phase="break", ends=self.clock() + rest * 60)
                hold.set_reason(REASON, False)
                msg = self._with_held(
                    f"Round {st['round']} of {st['cycles']} is done. Take a {rest} minute "
                    + ("long break; that was the last round." if last else "break."))
            else:
                if st["round"] >= st["cycles"]:
                    self.state = None
                    msg = f"The pomodoro set is complete: {st['cycles']} rounds. Well done."
                else:
                    st.update(round=st["round"] + 1, phase="work", ends=self.clock() + st["work"] * 60)
                    hold.set_reason(REASON, True)
                    msg = f"Break is over. Round {st['round']} of {st['cycles']}: back to work."
        try:
            self.announce(msg)
        except Exception:
            pass

    def _with_held(self, msg: str) -> str:
        if hold.active():
            return msg
        items = hold.drain()
        if not items:
            return msg
        return msg + " While you were focusing:\n" + hold.describe(items)

    def _record(self, st: dict) -> None:
        try:
            data = json.loads(self.log_path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
        day = date.fromtimestamp(self.clock()).isoformat()
        data[day] = int(data.get(day, 0)) + 1
        data = dict(sorted(data.items())[-60:])
        try:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(self.log_path, json.dumps(data))
        except Exception:
            pass

    def done_today(self) -> int:
        try:
            data = json.loads(self.log_path.read_text(encoding="utf-8"))
            return int(data.get(date.fromtimestamp(self.clock()).isoformat(), 0))
        except Exception:
            return 0

    def _ensure_thread(self) -> None:
        if self._thread is None or not self._thread.is_alive():
            self._stop.clear()
            self._thread = threading.Thread(target=self._loop, daemon=True, name="pomodoro")
            self._thread.start()

    def _loop(self) -> None:
        while not self._stop.wait(self.tick):
            if self.state is None:
                return
            self.step()


_timer: Pomodoro | None = None


def timer() -> Pomodoro:
    global _timer
    if _timer is None:
        _timer = Pomodoro()
    return _timer

"""Modes the user switches by voice: study, work, rest. One at a time, or none.

A mode changes how the assistant talks and what it may bring up by itself. It never holds back
what the user set for an exact time: reminders, calendar events and alarms are said in every mode.
Time spent in each mode is logged for the evening report. Everything stays on this PC."""
from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Callable

from core import hold

STATE = Path.home() / ".vortis" / "mode.json"
LOG = Path.home() / ".vortis" / "mode_log.json"
POLL = 20.0
GAP = 30 * 60          # the PC slept or Vortis was closed this long: the mode ended back then
KEEP_DAYS = 60
MAX_MINUTES = 12 * 60


@dataclass(frozen=True)
class Mode:
    key: str
    name: str               # Serbian, for the report and the HUD
    talks_first: bool       # may check-ins and news start a conversation
    holds: frozenset        # what waits for the end: message, todoist, report
    rules: str


MODES = {m.key: m for m in (
    Mode("study", "učenje", False, frozenset(("message", "todoist", "report")),
         "The user is studying. Explain step by step in short pieces and check understanding with one "
         "short question. A direct question gets its answer first, in the same turn, and then the explanation; "
         "maths goes to solve_math. When they are solving an exercise themselves, give a hint before the full "
         "solution, unless they ask for the solution. No small talk, news or unrelated suggestions."),
    Mode("work", "rad", False, frozenset(("message", "report")),
         "The user is working. Give the result first, in as few words as possible. Do not narrate steps, "
         "wait for a specialist when you or solve_math can answer now, make small talk or suggest anything unrelated."),
    Mode("rest", "odmor", True, frozenset(("todoist",)),
         "The user is resting. Be relaxed and warm. Do not bring up work, studying, deadlines or tasks "
         "unless the user does."),
)}

_lock = threading.RLock()
_state: dict | None = None
_loaded: Path | None = None
_listeners: list[Callable[[], None]] = []
_thread: threading.Thread | None = None
_stop = threading.Event()


def _read(path: Path, default):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(path)
    except OSError as e:
        print(f"[Modes] {path.name} not saved: {e}")


def _get() -> dict:
    global _state, _loaded
    if _state is None or _loaded != STATE:
        data = _read(STATE, {})
        try:
            ok = data.get("mode") in MODES
            _state = {"mode": data["mode"], "since": float(data["since"]), "seen": float(data["seen"]),
                      "until": float(data.get("until") or 0)} if ok else {}
        except (KeyError, TypeError, ValueError):
            _state = {}
        _loaded = STATE
    return _state


def _put(data: dict) -> None:
    global _state, _loaded
    _state, _loaded = data, STATE
    _write(STATE, data)


def _hud(mode: Mode | None) -> None:
    from core.hud_state import STATE as hud

    hud.update(assistant_mode=mode.name.upper() if mode else "")


def _changed(mode: Mode | None) -> None:
    _hud(mode)
    for cb in list(_listeners):
        try:
            cb()
        except Exception as e:
            print(f"[Modes] listener failed: {e}")


def on_change(cb: Callable[[], None]) -> None:
    if cb not in _listeners:
        _listeners.append(cb)


def current() -> Mode | None:
    with _lock:
        return MODES.get(_get().get("mode") or "")


def talks_first() -> bool:
    mode = current()
    return mode is None or mode.talks_first


def holds(kind: str) -> bool:
    mode = current()
    return mode is not None and kind in mode.holds


def status(now: float | None = None) -> dict:
    now = time.time() if now is None else now
    with _lock:
        st = dict(_get())
    if not st:
        return {"mode": "", "minutes": 0, "left": 0}
    return {"mode": st["mode"], "minutes": max(0, int((now - st["since"]) // 60)),
            "left": max(0, round((st["until"] - now) / 60)) if st["until"] else 0}


def _close(end: float) -> int:
    """Log the running mode up to `end`. Returns its whole minutes."""
    st = _get()
    end = max(st["since"], end)
    if end - st["since"] >= 60:
        limit = end - KEEP_DAYS * 86400
        rows = [r for r in _read(LOG, []) if isinstance(r, dict) and float(r.get("end") or 0) > limit]
        rows.append({"mode": st["mode"], "start": int(st["since"]), "end": int(end)})
        _write(LOG, rows)
    return int((end - st["since"]) // 60)


def _waiting(mode: Mode | None) -> list[dict]:
    """What was held, once nothing holds it any more."""
    if hold.active() or (mode is not None and "message" in mode.holds):
        return []
    return hold.drain()


def enter(key: str, minutes: int = 0, now: float | None = None) -> list[dict]:
    """Switch to a mode; returns what was held and can be told now."""
    mode = MODES[key]
    now = time.time() if now is None else now
    minutes = max(0, min(MAX_MINUTES, int(minutes or 0)))
    until = now + minutes * 60 if minutes else 0.0
    with _lock:
        st = _get()
        same = st.get("mode") == key
        if st and not same:
            _close(now)
        _put({"mode": key, "since": st["since"] if same else now, "seen": now, "until": until})
        items = _waiting(mode)
    if not same:
        _changed(mode)
    return items


def leave(now: float | None = None) -> tuple[Mode, int, list[dict]] | None:
    """End the mode: which one, how many minutes, and what was held meanwhile."""
    now = time.time() if now is None else now
    with _lock:
        mode = current()
        if mode is None:
            return None
        minutes = _close(now)
        _put({})
        items = _waiting(None)
    _changed(None)
    return mode, minutes, items


def step(now: float | None = None) -> str | None:
    """One look at the clock. Returns what to tell the user when the mode ended by itself."""
    now = time.time() if now is None else now
    with _lock:
        st = _get()
        if not st:
            return None
        if now - st["seen"] > GAP:
            end = min(st["seen"], st["until"] or st["seen"])
        elif st["until"] and now >= st["until"]:
            end = st["until"]
        else:
            _put({**st, "seen": now})
            return None
        mode, minutes, items = leave(end)
    text = (f"[MODE] Nobody asked just now. The {mode.key} mode has ended by itself after {minutes} "
            "minutes. Tell the user in their language, in one or two short sentences")
    return text + (", and what came in meanwhile:\n" + hold.describe(items) if items else ".")


def minutes_on(day: date, now: float | None = None) -> dict[str, int]:
    """Whole minutes per mode on one local day, the running mode included."""
    now = time.time() if now is None else now
    lo = datetime(day.year, day.month, day.day).timestamp()
    nxt = day + timedelta(days=1)
    hi = datetime(nxt.year, nxt.month, nxt.day).timestamp()
    with _lock:
        rows, st = list(_read(LOG, [])), dict(_get())
    if st:
        rows.append({"mode": st["mode"], "start": st["since"], "end": now})
    total: dict[str, float] = {}
    for r in rows:
        try:
            spent = min(float(r["end"]), hi) - max(float(r["start"]), lo)
        except (KeyError, TypeError, ValueError):
            continue
        if r.get("mode") in MODES and spent > 0:
            total[r["mode"]] = total.get(r["mode"], 0) + spent
    return {k: int(v // 60) for k, v in total.items() if v >= 60}


def block() -> str:
    mode = current()
    if mode is None:
        return ""
    return (f"[MODE: {mode.key}]\n{mode.rules} Session rules set by the user outrank this. "
            "When the user says they are done or switches, call work_mode at once.\n")


def _loop() -> None:
    from core import away

    while True:
        try:
            text = step()
            if text:
                away.deliver(text)
        except Exception as e:
            print(f"[Modes] {e}")
        if _stop.wait(POLL):
            return


def start() -> None:
    global _thread
    with _lock:
        if _thread is None or not _thread.is_alive():
            _hud(current())
            _stop.clear()
            _thread = threading.Thread(target=_loop, daemon=True, name="modes")
            _thread.start()

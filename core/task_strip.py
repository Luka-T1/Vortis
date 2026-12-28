"""The task strip: what Vortis is working on right now, for the corner of the HUD.

    snapshot() -> {"rows": [[title, state, note, progress, age], ...], "more": n}

It lists background jobs, tool calls that take longer than a moment, and
engine tasks waiting their turn, then shows how each one ended for a short
while. progress is 0..1, or -1 when nobody knows how much is left: a made-up
percentage would be worse than none. Ages are whole minutes on purpose, so an
unchanged task does not repaint the HUD every second.
"""
from __future__ import annotations

import time

from core import lifecycle

MAX_ROWS = 3
INLINE_AFTER = 3.0     # a quick tool call is over before anyone could read it
DONE_FOR = 20.0
FAILED_FOR = 60.0

_ENDED = {lifecycle.COMPLETED: "DONE", lifecycle.FAILED: "FAILED", lifecycle.CANCELLED: "CANCELLED"}
_WAITING = {"queued": "QUEUED", "waiting_quota": "WAITING FOR QUOTA"}
_ORDER = {"NEEDS YOU": 0, "RUNNING": 1, "WAITING FOR QUOTA": 2, "QUEUED": 3,
          "FAILED": 4, "DONE": 5, "CANCELLED": 6}


def _short(text, limit: int) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _age(seconds: float) -> str:
    minutes = int(max(0.0, seconds) // 60)
    if minutes < 1:
        return "<1 MIN"
    return f"{minutes} MIN" if minutes < 60 else f"{minutes // 60} H {minutes % 60} MIN"


def _title(job) -> str:
    # An unnamed tool call is titled by its function, e.g. "web_search".
    title = job.title
    return _short(title if " " in title else title.replace("_", " "), 60)


def _rounds(task: dict | None) -> float:
    if not task:
        return -1
    budget = (task.get("budget") or {}).get("rounds") or 0
    used = (task.get("used") or {}).get("rounds") or 0
    return round(min(0.95, used / budget), 2) if budget else -1


def _error(job) -> str:
    from core.basics import plain

    return plain.reason(job.error) if plain.is_raw(job.error) else job.error


def _ended(job) -> tuple[str, float]:
    """How the job ended and when; delivery later on does not count."""
    for at, status, _note in reversed(job.history):
        if status in _ENDED:
            return _ENDED[status], at
    return "", 0.0


def _row(job, task: dict | None, now: float):
    background = job.detached or job.origin != "voice"
    if job.status in lifecycle.OPEN:
        if not background and now - job.created < INLINE_AFTER:
            return None
        if job.status == lifecycle.REQUIRES_USER_INPUT:
            state, note = "NEEDS YOU", job.question
        else:
            state = _WAITING.get((task or {}).get("status"), "RUNNING")
            note = job.progress[-1] if job.progress else ""
        return [_title(job), state, _short(note, 90), _rounds(task), _age(now - job.created)]
    state, at = _ended(job)
    if not background or not state or now - at > (FAILED_FOR if state == "FAILED" else DONE_FOR):
        return None
    note = _error(job) if state == "FAILED" else ""
    return [_title(job), state, _short(note, 90), 1 if state == "DONE" else -1, ""]


def snapshot(reg=None, tasks: list | None = None, now: float | None = None) -> dict:
    reg = reg or lifecycle.registry()
    now = time.time() if now is None else now
    if tasks is None:
        from core.tasks import desktop

        engine = desktop.engine()
        tasks = engine.list(20) if engine else []
    by_id = {t.get("id"): t for t in tasks}
    rows, seen = [], set()
    for job in reg.jobs(100):
        seen.add(job.id)
        row = _row(job, by_id.get(job.id), now)
        if row:
            rows.append(row)
    for t in tasks:     # queued, and not started since Vortis came up: no job yet
        if t.get("id") not in seen and t.get("status") in _WAITING:
            rows.append([_short(t.get("title") or "task", 60), _WAITING[t["status"]], "", _rounds(t), ""])
    rows.sort(key=lambda r: _ORDER[r[1]])
    return {"rows": rows[:MAX_ROWS], "more": max(0, len(rows) - MAX_ROWS)}

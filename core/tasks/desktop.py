"""core/tasks/desktop.py — the task engine as the desktop app runs it.

Where tasks and reports live on this computer, and how a finished task reaches
the person: a line in the activity log, the result in the content panel, and a
sentence spoken through the same channel plugins use (player.request_say), so
the assistant says it in the user's own language rather than reading English
out of this file.

main.py calls attach(ui) once the interface exists, which is also what resumes
anything a restart interrupted. The background_tasks tool calls ensure(), so a
test harness or a plugin without main.py still gets an engine.
"""
from __future__ import annotations

import threading
import time
from pathlib import Path

_BASE = Path(__file__).resolve().parent.parent.parent
_lock = threading.Lock()
_engine = None
_player = None


def tasks_dir() -> Path:
    return _BASE / "memory" / "tasks"


def reports_dir() -> Path:
    return _BASE / "reports"


def agents_dir() -> Path:
    return _BASE / "agents"


def _max_parallel() -> int:
    try:
        from memory.config_manager import load_api_keys
        return max(1, min(4, int(load_api_keys().get("tasks_max_parallel") or 2)))
    except Exception:
        return 2


def ensure(player=None):
    global _engine, _player
    with _lock:
        if player is not None:
            _player = player
        if _engine is None:
            from core import lifecycle
            from core.tasks.engine import TaskEngine
            _engine = TaskEngine(tasks_dir(), reports_dir(), [agents_dir()],
                                 notify=_notify, max_parallel=_max_parallel())
            lifecycle.registry().listen(_on_job)
        return _engine


def attach(player):
    eng = ensure(player)
    _redeliver(eng)
    return eng


def engine():
    return _engine


_REDELIVER_WINDOW = 12 * 3600


def _redeliver(eng) -> None:
    now = time.time()
    for t in eng.list(50):
        if t.get("delivered") or (t.get("deliver") or "voice") == "silent":
            continue
        if t.get("status") not in ("done", "failed"):
            continue
        if now - float(t.get("finished") or 0) > _REDELIVER_WINDOW:
            continue
        _notify(t["status"], t, t.get("result") or t.get("error") or "")


def _on_job(job, status: str, note: str) -> None:
    from core import lifecycle
    if job.origin != "engine" or _engine is None:
        return
    if status == lifecycle.DELIVERED or (status == lifecycle.FAILED and job.failure_reported):
        _engine.store.update(job.id, delivered=time.time())


def track(task: dict):
    from core import lifecycle
    reg = lifecycle.registry()
    job = reg.get(task["id"])
    if job is None:
        owner = lifecycle.current()
        job = reg.new(task.get("title") or "Background task", request=task.get("task") or "",
                      origin="engine", foreground=owner is not None, job_id=task["id"],
                      context={"agent": task.get("agent"), "deliver": task.get("deliver")})
        if owner is not None:
            job.turn = owner.turn
        job.detached = True
    return job


def _call(method: str, *args) -> None:
    fn = getattr(_player, method, None)
    if callable(fn):
        try:
            fn(*args)
        except Exception as e:
            print(f"[Tasks] {method} failed: {e}")


def _notify(event: str, task: dict | None, text: str) -> None:
    if not task:
        return
    from core import lifecycle
    reg = lifecycle.registry()
    job = track(task)
    title = task.get("title") or ""
    deliver = task.get("deliver") or "voice"
    if event == "started":
        reg.start(job)
        _call("write_log", f"SYS: Background task started — {title}")
    elif event == "progress":
        reg.report(job, text)
    elif event == "done":
        _call("write_log", f"SYS: Background task finished — {title}")
        reg.start(job)
        if not reg.complete(job, task.get("result") or "") and job.status != lifecycle.COMPLETED:
            return
        if deliver == "silent":
            reg.delivered(job)
            return
        report = task.get("report") or ""
        body = f"{title}\n\n{(task.get('result') or '').strip()}"
        if report:
            body += f"\n\n— Full report: {report}"
        view = lifecycle.JobPlayer(job, _player, reg)
        view.show_content("BACKGROUND TASK", body[:4000])
        if deliver == "voice":
            from core import outcome
            view.request_say(
                "[BACKGROUND TASK FINISHED] A task the user gave you earlier is done: "
                f"'{(task.get('task') or '')[:200]}'. Tell the user in one or two sentences "
                "what came of it — the headline, not the whole result — and that the full "
                "result is on the screen and saved as a report. Speak in the user's language. "
                "Do not call any tool for this.\n"
                + outcome.untrusted("task-result", (task.get("result") or "")[:3000]))
        lifecycle.settle(job, reg)
    elif event == "failed":
        from core.basics import plain

        error = task.get("error") or "unknown reason"
        why = plain.reason(error) if plain.is_raw(error) else error[:200]
        print(f"[Tasks] {title} failed: {error[:400]}")
        _call("write_log", f"ERR: Background task failed — {title}: {why[:160]}")
        reg.start(job)
        if not reg.fail(job, task.get("error") or "unknown reason"):
            return
        if deliver == "silent":
            reg.delivered(job)
            return
        lifecycle.outbox().push(job,
            f"[BACKGROUND TASK FAILED] The background task '{title[:120]}' could not finish: "
            f"{why}. Tell the user in one short "
            f"sentence, in their language. Do not call any tool for this.")
    elif event == "waiting":
        _call("write_log", f"SYS: Background task waiting for a model (quota) — {title}")
    elif event == "cancelled":
        reg.cancel(job, "cancelled")
        _call("write_log", f"SYS: Background task cancelled — {title}")

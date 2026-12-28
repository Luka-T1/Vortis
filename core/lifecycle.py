from __future__ import annotations

import copy
import json
import secrets
import threading
import time
import traceback
from pathlib import Path

RECEIVED = "received"
ACKNOWLEDGED = "acknowledged"
EXECUTING = "executing"
COMPLETED = "completed"
DELIVERED = "delivered"
FAILED = "failed"
REQUIRES_USER_INPUT = "requires_user_input"
CANCELLED = "cancelled"

STATES = (RECEIVED, ACKNOWLEDGED, EXECUTING, COMPLETED, DELIVERED, FAILED,
          REQUIRES_USER_INPUT, CANCELLED)
FINAL = (DELIVERED, FAILED, CANCELLED)
OPEN = (RECEIVED, ACKNOWLEDGED, EXECUTING, REQUIRES_USER_INPUT)

_NEXT = {
    RECEIVED: {ACKNOWLEDGED, EXECUTING, FAILED, CANCELLED},
    ACKNOWLEDGED: {EXECUTING, COMPLETED, FAILED, CANCELLED, REQUIRES_USER_INPUT},
    EXECUTING: {COMPLETED, FAILED, CANCELLED, REQUIRES_USER_INPUT},
    REQUIRES_USER_INPUT: {EXECUTING, COMPLETED, FAILED, CANCELLED},
    COMPLETED: {DELIVERED},
    DELIVERED: set(),
    FAILED: set(),
    CANCELLED: set(),
}

_HISTORY = 200


class InvalidTransition(RuntimeError):
    pass


def new_id() -> str:
    return f"j{time.strftime('%H%M%S')}{secrets.token_hex(3)}"


class Job:
    def __init__(self, title: str, request: str = "", origin: str = "voice",
                 context: dict | None = None, turn: int | None = None, job_id: str = "",
                 clock=time.time):
        self.id = job_id or new_id()
        self.title = " ".join(str(title or "task").split())[:80] or "task"
        self.request = str(request or "")
        self.origin = origin
        self.context = copy.deepcopy(dict(context or {}))
        self.turn = turn
        self.status = RECEIVED
        self.created = clock()
        self.updated = self.created
        self.delivered_at = 0.0
        self.result = ""
        self.error = ""
        self.question = ""
        self.progress: list[str] = []
        self.history: list[tuple[float, str, str]] = [(self.created, RECEIVED, "")]
        self.detached = False
        self.views: list[tuple[str, tuple, dict]] = []
        self.spoken = 0
        self.shown = 0
        self.pending = 0
        self.failure_reported = False
        self.spoken_mark = 0
        self.cancel_event = threading.Event()

    @property
    def cancelled(self) -> bool:
        return self.cancel_event.is_set()

    @property
    def done(self) -> bool:
        return self.status in FINAL

    def as_dict(self) -> dict:
        return {
            "id": self.id, "title": self.title, "request": self.request[:500],
            "origin": self.origin, "status": self.status, "turn": self.turn,
            "created": self.created, "updated": self.updated,
            "delivered_at": self.delivered_at, "result": self.result[:4000],
            "error": self.error[:500], "question": self.question[:500],
            "progress": self.progress[-10:], "detached": self.detached,
            "history": [list(h) for h in self.history[-20:]],
        }


class Registry:
    def __init__(self, clock=time.time, path: Path | None = None, log=print):
        self._clock = clock
        self._lock = threading.RLock()
        self._jobs: dict[str, Job] = {}
        self._order: list[str] = []
        self._turn = 0
        self._listeners: list = []
        self._path = Path(path) if path else None
        self._log = log

    @property
    def turn(self) -> int:
        return self._turn

    def listen(self, fn) -> None:
        self._listeners.append(fn)

    def user_turn(self, text: str = "") -> int:
        with self._lock:
            self._turn += 1
            return self._turn

    def new(self, title: str, request: str = "", origin: str = "voice",
            context: dict | None = None, foreground: bool = True, job_id: str = "") -> Job:
        with self._lock:
            if job_id and job_id in self._jobs:
                return self._jobs[job_id]
            job = Job(title, request, origin, context,
                      self._turn if foreground else None, job_id, self._clock)
            self._jobs[job.id] = job
            self._order.append(job.id)
            self._prune()
        self._emit(job, RECEIVED, "")
        return job

    def get(self, job_id: str) -> Job | None:
        with self._lock:
            return self._jobs.get(str(job_id or ""))

    def jobs(self, limit: int = 20, include_inline: bool = True) -> list[Job]:
        with self._lock:
            items = [self._jobs[i] for i in reversed(self._order)]
        if not include_inline:
            items = [j for j in items if j.detached or j.origin != "voice"]
        return items[:limit]

    def running(self) -> list[Job]:
        with self._lock:
            return [self._jobs[i] for i in self._order if self._jobs[i].status in OPEN]

    def active(self) -> Job | None:
        with self._lock:
            for i in reversed(self._order):
                job = self._jobs[i]
                if job.turn is not None and job.turn == self._turn:
                    return job
        return None

    def owns_screen(self, job: Job) -> bool:
        with self._lock:
            return job.turn is not None and job.turn == self._turn and not job.cancelled

    def may_show(self, job: Job) -> bool:
        """A result the user asked for always goes on the screen, also when he
        has said something else since. Only work nobody asked for stays off it."""
        with self._lock:
            return job.turn is not None and not job.cancelled

    def claim_screen(self, job: Job) -> None:
        with self._lock:
            job.turn = self._turn

    def move(self, job: Job, status: str, note: str = "") -> bool:
        with self._lock:
            if status == job.status:
                return False
            if status not in _NEXT.get(job.status, set()):
                raise InvalidTransition(f"{job.id}: {job.status} -> {status}")
            job.status = status
            job.updated = self._clock()
            job.history.append((job.updated, status, " ".join(str(note or "").split())[:200]))
        self._emit(job, status, note)
        if status in FINAL:
            self._save()
        return True

    def acknowledge(self, job: Job, note: str = "") -> None:
        if job.status == RECEIVED:
            self.move(job, ACKNOWLEDGED, note)

    def start(self, job: Job) -> None:
        self.acknowledge(job)
        if job.status in (ACKNOWLEDGED, REQUIRES_USER_INPUT):
            self.move(job, EXECUTING)

    def report(self, job: Job, text: str) -> None:
        text = " ".join(str(text or "").split())
        if text and job.status in OPEN:
            with self._lock:
                job.progress.append(text[:300])
                job.updated = self._clock()

    def ask_user(self, job: Job, question: str) -> None:
        if job.status in (ACKNOWLEDGED, EXECUTING):
            job.question = str(question or "")
            self.move(job, REQUIRES_USER_INPUT, question)

    def complete(self, job: Job, result: str = "") -> bool:
        if job.cancelled or job.status not in OPEN:
            return False
        if result:
            job.result = str(result)
        if job.status == RECEIVED:
            self.move(job, ACKNOWLEDGED)
        self.move(job, COMPLETED)
        return True

    def fail(self, job: Job, error) -> bool:
        if job.cancelled or job.status not in OPEN + (COMPLETED,):
            return False
        job.error = str(error or "unknown error")
        job.spoken_mark = job.spoken
        if job.status == COMPLETED:
            with self._lock:
                job.status = FAILED
                job.updated = self._clock()
                job.history.append((job.updated, FAILED, job.error[:200]))
            self._emit(job, FAILED, job.error)
            self._save()
            return True
        self.move(job, FAILED, job.error)
        return True

    def cancel(self, job: Job, note: str = "") -> bool:
        if job.status in FINAL or job.status == COMPLETED:
            return False
        job.cancel_event.set()
        self.move(job, CANCELLED, note)
        return True

    def delivered(self, job: Job) -> bool:
        with self._lock:
            if job.status == COMPLETED:
                job.delivered_at = self._clock()
            elif job.status == FAILED and not job.failure_reported:
                job.failure_reported = True
                job.delivered_at = self._clock()
            else:
                return False
        if job.status == FAILED:
            self._emit(job, FAILED, "reported")
            self._save()
            return True
        return self.move(job, DELIVERED)

    def _emit(self, job: Job, status: str, note: str) -> None:
        for fn in list(self._listeners):
            try:
                fn(job, status, note)
            except Exception:
                traceback.print_exc()

    def _prune(self) -> None:
        while len(self._order) > _HISTORY:
            for i, jid in enumerate(self._order):
                if self._jobs[jid].status in FINAL:
                    self._jobs.pop(jid, None)
                    self._order.pop(i)
                    break
            else:
                return

    def _save(self) -> None:
        if not self._path:
            return
        try:
            from core.tasks.store import write_json
            with self._lock:
                data = [self._jobs[i].as_dict() for i in self._order
                        if self._jobs[i].status in FINAL and
                        (self._jobs[i].detached or self._jobs[i].origin != "voice")][-50:]
            write_json(self._path, data)
        except Exception as e:
            self._log(f"[Jobs] history not saved: {e}")


_local = threading.local()


def current() -> Job | None:
    return getattr(_local, "job", None)


def within(job: Job | None, fn, *args, **kwargs):
    previous = getattr(_local, "job", None)
    _local.job = job
    try:
        return fn(*args, **kwargs)
    finally:
        _local.job = previous


_state_lock = threading.Lock()
_registry: Registry | None = None
_outbox = None
_player = None


def registry() -> Registry:
    global _registry
    with _state_lock:
        if _registry is None:
            _registry = Registry(path=Path.home() / ".vortis" / "jobs.json")
        return _registry


def outbox():
    global _outbox
    from core.delivery import Outbox
    with _state_lock:
        if _outbox is None:
            _outbox = Outbox(registry_fn=registry, sink=_default_sink)
        return _outbox


def _default_sink(text: str) -> bool:
    say = getattr(_player, "request_say", None)
    if not callable(say):
        return False
    say(text)
    return True


def bind(player=None, say=None, ready=None) -> None:
    global _player
    if player is not None:
        _player = player
    box = outbox()
    box.bind(sink=say or _default_sink, ready=ready)


def reset(reg: Registry | None = None, box=None, player=None) -> None:
    global _registry, _outbox, _player
    with _state_lock:
        if _outbox is not None and _outbox is not box:
            _outbox.stop()
        _registry, _outbox, _player = reg, box, player


class JobPlayer:
    def __init__(self, job: Job, player, reg: Registry | None = None, box=None):
        self._job = job
        self._player = player
        self._reg = reg or registry()
        self._box = box

    @property
    def job(self) -> Job:
        return self._job

    def _outbox(self):
        return self._box or outbox()

    def request_say(self, instruction: str) -> None:
        if self._job.cancelled:
            return
        self._outbox().push(self._job, str(instruction or ""))

    def write_log(self, text: str) -> None:
        if text and not self._job.cancelled:
            self._reg.report(self._job, str(text).split(":", 1)[-1])
        fn = getattr(self._player, "write_log", None)
        if callable(fn):
            fn(text)

    def __getattr__(self, name: str):
        target = getattr(self._player, name)
        if not (name.startswith("show_") and callable(target)):
            return target

        def view(*args, **kwargs):
            if self._job.cancelled:
                return None
            self._job.views.append((name, args, kwargs))
            if name == "show_content" and len(args) >= 2 and not self._job.result:
                self._job.result = str(args[1])
            if self._reg.may_show(self._job):
                self._job.shown += 1
                return target(*args, **kwargs)
            _keep(self._job, name, args)
            log = getattr(self._player, "write_log", None)
            if callable(log):
                log(f"SYS: '{self._job.title}' is ready — kept in task history.")
            return None

        return view


def _keep(job: Job, name: str, args: tuple) -> None:
    if name != "show_content" or len(args) < 2:
        return
    try:
        from core import reports
        reports.remember(str(args[0]), str(args[1]))
    except Exception:
        pass


def replay(job: Job, player) -> bool:
    if not job.views:
        return False
    name, args, kwargs = job.views[-1]
    fn = getattr(player, name, None)
    if not callable(fn):
        return False
    fn(*args, **kwargs)
    job.shown += 1
    return True


def settle(job: Job, reg: Registry | None = None, box=None) -> None:
    reg = reg or registry()
    box = box or outbox()
    if job.pending:
        return
    if job.status == COMPLETED:
        if job.spoken or (job.shown and reg.owns_screen(job)):
            reg.delivered(job)
        else:
            box.push(job, _finished_note(job, reg))
    elif job.status == FAILED and not job.failure_reported:
        if job.spoken > job.spoken_mark:
            reg.delivered(job)
        else:
            box.push(job, _failed_note(job))


def _finished_note(job: Job, reg: Registry) -> str:
    body = (job.result or "").strip()
    if job.views and not job.shown:
        where = "It is saved in task history."
    elif job.views:
        where = "The full result is on the screen."
    else:
        where = ""
    from core import outcome
    return (f"The task '{job.title}' has finished. Tell the user in one or two sentences, in "
            f"their language, what came of it. {where} Do not call any tool for this.\n"
            + outcome.untrusted("task-result", body[:3000]))


def _failed_note(job: Job) -> str:
    from core.basics import plain

    why = plain.reason(job.error) if plain.is_raw(job.error) else job.error[:300]
    return (f"The task '{job.title}' failed: {why}. Tell the user in one short "
            f"sentence, in their language, and say they can ask again. Do not call any tool for this.")


def spawn(title: str, target, *args, player=None, name: str = "", on_error=None,
          reg: Registry | None = None, box=None) -> Job:
    reg = reg or registry()
    job = current()
    if job is None or job.done or job.status == COMPLETED:
        job = reg.new(title, origin="background")
    else:
        job.title = " ".join(str(title or job.title).split())[:80] or job.title
    job.detached = True
    reg.start(job)
    proxy = JobPlayer(job, player, reg, box)

    def work():
        try:
            within(job, target, *args, proxy)
        except Exception as e:
            traceback.print_exc()
            if job.cancelled:
                return
            reg.fail(job, f"{type(e).__name__}: {e}" if not str(e) else str(e))
            if on_error is not None and not job.cancelled:
                try:
                    message = on_error(e)
                except Exception:
                    message = None
                if message:
                    (box or outbox()).push(job, message)
                    return
            settle(job, reg, box)
            return
        if job.cancelled:
            return
        reg.complete(job, job.result or (job.progress[-1] if job.progress else ""))
        settle(job, reg, box)

    threading.Thread(target=work, daemon=True, name=name or f"job-{job.id}").start()
    return job


def describe(job: Job) -> str:
    age = max(0, int(time.time() - job.created))
    when = f"{age // 60} min ago" if age >= 60 else f"{age} s ago"
    return f"{job.id} [{job.status}] {job.title} · {when}"


def snapshot(limit: int = 20) -> str:
    return json.dumps([j.as_dict() for j in registry().jobs(limit, include_inline=False)],
                      ensure_ascii=False)

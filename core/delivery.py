from __future__ import annotations

import threading
import time
import traceback
from collections import deque

RETRY = (2.0, 4.0, 8.0, 15.0, 30.0, 60.0)
GIVE_UP = 3 * 3600.0


class Item:
    __slots__ = ("job", "text", "tries", "next_at", "since")

    def __init__(self, job, text: str, now: float):
        self.job = job
        self.text = text
        self.tries = 0
        self.next_at = now
        self.since = now


def frame(job, text: str, foreground: bool) -> str:
    head = (f"[TASK RESULT {job.id} — {job.title}] This is the outcome of an earlier request, "
            f"delivered once. It is not a new request: do not resume, repeat or continue that "
            f"task afterwards, and keep it apart from whatever the user asks next.")
    if not foreground:
        head += (" The user has moved on to something else since: keep it to one short "
                 "sentence. If it has something to show, it is already on the screen: never ask "
                 "whether to show it.")
    return f"{head}\n{text}"


class Outbox:
    def __init__(self, registry_fn, sink=None, ready=None, clock=time.monotonic,
                 retry=RETRY, give_up: float = GIVE_UP, tick: float = 0.5,
                 log=print, autostart: bool = True):
        self._registry_fn = registry_fn
        self._sink = sink
        self._ready = ready
        self._clock = clock
        self._retry = tuple(retry) or (2.0,)
        self._give_up = give_up
        self._tick = tick
        self._log = log
        self._lock = threading.RLock()
        self._queue: deque[Item] = deque()
        self._wake = threading.Event()
        self._halt = threading.Event()
        self._thread = None
        self.lost: list[Item] = []
        if autostart:
            self.start()

    def bind(self, sink=None, ready=None) -> None:
        with self._lock:
            if sink is not None:
                self._sink = sink
            self._ready = ready
        self._wake.set()

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._loop, daemon=True, name="delivery")
            self._thread.start()

    def stop(self) -> None:
        self._halt.set()
        self._wake.set()

    def push(self, job, text: str) -> Item | None:
        text = str(text or "").strip()
        if not text or job.cancelled:
            return None
        item = Item(job, text, self._clock())
        with self._lock:
            job.pending += 1
            self._queue.append(item)
        self._wake.set()
        return item

    def pending(self) -> list[Item]:
        with self._lock:
            return list(self._queue)

    def flush(self) -> None:
        self._wake.set()

    def _loop(self) -> None:
        while not self._halt.is_set():
            try:
                self.step()
            except Exception:
                traceback.print_exc()
            self._wake.wait(self._tick)
            self._wake.clear()

    def _is_ready(self) -> bool:
        ready = self._ready
        if ready is None:
            return True
        try:
            return bool(ready())
        except Exception:
            return False

    def step(self) -> bool:
        with self._lock:
            if not self._queue:
                return False
            item = self._queue[0]
            now = self._clock()
            if item.job.cancelled:
                self._queue.popleft()
                item.job.pending -= 1
                return False
            if now < item.next_at:
                return False
            if now - item.since > self._give_up:
                self._queue.popleft()
                item.job.pending -= 1
                self.lost.append(item)
                self._log(f"[Delivery] gave up on '{item.job.title}' after {item.tries} tries")
                return False
            sink = self._sink
        if sink is None or not self._is_ready():
            return False
        reg = self._registry_fn()
        text = frame(item.job, item.text, reg.owns_screen(item.job))
        try:
            ok = bool(sink(text))
        except Exception as e:
            self._log(f"[Delivery] {e}")
            ok = False
        with self._lock:
            if not ok:
                item.tries += 1
                item.next_at = self._clock() + self._retry[min(item.tries, len(self._retry)) - 1]
                return False
            if self._queue and self._queue[0] is item:
                self._queue.popleft()
            item.job.pending -= 1
            item.job.spoken += 1
        from core import lifecycle
        lifecycle.settle(item.job, reg, self)
        return True

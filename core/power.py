from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Callable

LISTENING = "LISTENING"
SLEEPING = "SLEEPING"
MUTED = "MUTED"
SHUTTING_DOWN = "SHUTTING_DOWN"
RESTARTING = "RESTARTING"

STATES = (LISTENING, SLEEPING, MUTED, SHUTTING_DOWN, RESTARTING)
FINAL = (SHUTTING_DOWN, RESTARTING)

WAKE = "wake"
SLEEP = "sleep"
MUTE = "mute"
UNMUTE = "unmute"
SHUTDOWN = "shutdown"
RESTART = "restart"

EVENTS = (WAKE, SLEEP, MUTE, UNMUTE, SHUTDOWN, RESTART)

VOICE = "voice"
WAKE_WORD = "wake word"
MANUAL = ("hotkey", "button", "tray", "keyboard", "typed", "gesture", "phone", "ptt")

_TABLE = {
    (SLEEPING, WAKE): LISTENING,
    (LISTENING, SLEEP): SLEEPING,
    (LISTENING, MUTE): MUTED,
    (SLEEPING, MUTE): MUTED,
    (MUTED, UNMUTE): LISTENING,
    (MUTED, WAKE): LISTENING,
    (SLEEPING, UNMUTE): LISTENING,
}


@dataclass
class Change:
    before: str
    after: str
    event: str
    source: str
    at: float = field(default_factory=time.time)

    @property
    def changed(self) -> bool:
        return self.before != self.after


def heard_by_ear(state: str, source: str) -> bool:
    if source == WAKE_WORD:
        return state == SLEEPING
    if source == VOICE:
        return state == LISTENING
    return True


def next_state(state: str, event: str, source: str = VOICE) -> str:
    if state in FINAL or event not in EVENTS or state not in STATES:
        return state
    if not heard_by_ear(state, source):
        return state
    if event == SHUTDOWN:
        return SHUTTING_DOWN
    if event == RESTART:
        return RESTARTING
    if state == MUTED and event == WAKE and source not in MANUAL:
        return state
    return _TABLE.get((state, event), state)


class PowerState:
    def __init__(self, initial: str = LISTENING):
        if initial not in STATES:
            raise ValueError(initial)
        self._state = initial
        self._lock = threading.RLock()
        self._listeners: list[Callable[[Change], None]] = []
        self.history: list[Change] = []

    @property
    def state(self) -> str:
        return self._state

    @property
    def awake(self) -> bool:
        return self._state == LISTENING

    @property
    def muted(self) -> bool:
        return self._state == MUTED

    @property
    def asleep(self) -> bool:
        return self._state == SLEEPING

    def accepts_audio(self) -> bool:
        return self._state == LISTENING

    def feeds_wake_word(self) -> bool:
        return self._state == SLEEPING

    def subscribe(self, fn: Callable[[Change], None]) -> None:
        self._listeners.append(fn)

    def send(self, event: str, source: str = VOICE) -> Change:
        with self._lock:
            before = self._state
            after = next_state(before, event, source)
            self._state = after
            change = Change(before, after, event, source)
            if change.changed:
                self.history = (self.history + [change])[-50:]
        if change.changed:
            for fn in list(self._listeners):
                try:
                    fn(change)
                except Exception as e:
                    print(f"[Power] listener error: {e}")
        return change

    def force(self, state: str, source: str = "system") -> Change:
        if state not in STATES:
            raise ValueError(state)
        with self._lock:
            before = self._state
            if before in FINAL:
                return Change(before, before, "force", source)
            self._state = state
            change = Change(before, state, "force", source)
            if change.changed:
                self.history = (self.history + [change])[-50:]
        if change.changed:
            for fn in list(self._listeners):
                try:
                    fn(change)
                except Exception as e:
                    print(f"[Power] listener error: {e}")
        return change

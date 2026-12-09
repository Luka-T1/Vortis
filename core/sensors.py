"""
core/sensors.py - what is watching the camera or the screen right now, and
one switch that stops all of it.

The microphone has its own indicator and mute. A feature that watches the
camera (gestures, the camera backdrop, the camera stream, face lock) or the
screen (the operator, the HUD mirror shared to a TV or phone) registers here
while it runs; the HUD shows each one, and "Stop all" asks every one of them
to stop and mutes the microphone.

    sensors.start("gestures", "camera", stop=service.stop)   while it runs
    sensors.stop("gestures")                                 when it ends

`stop` is what "Stop" does: it must make the feature end soon, and the
feature then calls sensors.stop itself. A one-shot picture (one screenshot or
photo) is not registered: it is over before anyone could press anything.
Nothing here keeps or sees any frame - only names.

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0.
"""
from __future__ import annotations

import threading
from typing import Callable, Optional

KINDS = ("camera", "screen")

_lock = threading.Lock()
_active: dict[str, dict] = {}            # key -> {"kind", "stop"}
_listeners: list[Callable[[], None]] = []
_on_stop_all: list[Callable[[], None]] = []


def _notify() -> None:
    for fn in list(_listeners):
        try:
            fn()
        except Exception as e:
            print(f"[Sensors] listener failed: {type(e).__name__}: {e}")


def subscribe(fn: Callable[[], None]) -> None:
    """`fn()` after every change, on whatever thread made it."""
    if fn not in _listeners:
        _listeners.append(fn)


def on_stop_all(fn: Callable[[], None]) -> None:
    """`fn()` when the user asks to stop everything (the app mutes the mic here)."""
    if fn not in _on_stop_all:
        _on_stop_all.append(fn)


def start(key: str, kind: str, stop: Optional[Callable[[], None]] = None) -> None:
    if kind not in KINDS or not key:
        return
    with _lock:
        _active[key] = {"kind": kind, "stop": stop}
    _notify()


def stop(key: str) -> None:
    """The feature has ended (it calls this itself)."""
    with _lock:
        gone = _active.pop(key, None)
    if gone is not None:
        _notify()


def active() -> dict[str, list[str]]:
    """{"camera": [keys], "screen": [keys]} - only kinds in use."""
    with _lock:
        out: dict[str, list[str]] = {}
        for key, item in _active.items():
            out.setdefault(item["kind"], []).append(key)
    return out


def listing() -> list[list[str]]:
    """[[kind, key], ...] for the HUD, camera first."""
    with _lock:
        items = [[v["kind"], k] for k, v in _active.items()]
    return sorted(items, key=lambda i: (KINDS.index(i[0]), i[1]))


def describe() -> str:
    now = active()
    if not now:
        return "Nothing is watching the camera or the screen."
    parts = [f"{kind}: {', '.join(sorted(keys))}" for kind, keys in now.items()]
    return "Watching now - " + "; ".join(parts) + "."


def stop_kind(kind: str) -> list[str]:
    """Ask every feature of this kind to stop. Returns their keys."""
    with _lock:
        items = [(k, v) for k, v in _active.items() if v["kind"] == kind]
    for key, item in items:
        _ask_to_stop(key, item)
    return [k for k, _ in items]


def stop_all(mic: bool = True) -> list[str]:
    """Ask every watching feature to stop, and (by default) mute the mic.
    Returns the keys asked to stop."""
    with _lock:
        items = list(_active.items())
    for key, item in items:
        _ask_to_stop(key, item)
    if mic:
        for fn in list(_on_stop_all):
            try:
                fn()
            except Exception as e:
                print(f"[Sensors] stop-all hook failed: {type(e).__name__}: {e}")
    return [k for k, _ in items]


def _ask_to_stop(key: str, item: dict) -> None:
    fn = item.get("stop")
    if fn is None:
        stop(key)               # nothing to ask: it is only shown, so it goes
        return
    try:
        fn()
    except Exception as e:
        print(f"[Sensors] stopping {key} failed: {type(e).__name__}: {e}")
        stop(key)


def reset() -> None:
    """Tests only."""
    with _lock:
        _active.clear()
    _listeners.clear()
    _on_stop_all.clear()

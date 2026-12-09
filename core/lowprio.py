from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

THREAD_SET_INFORMATION = 0x0020
TH32CS_SNAPTHREAD = 0x4
LOWEST = -2


class _Entry(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("tid", wintypes.DWORD),
                ("owner", wintypes.DWORD), ("base", wintypes.LONG), ("delta", wintypes.LONG),
                ("flags", wintypes.DWORD)]


def thread_ids() -> set[int]:
    if sys.platform != "win32":
        return set()
    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0)
    out: set[int] = set()
    if not snap or snap == wintypes.HANDLE(-1).value:
        return out
    entry = _Entry()
    entry.size = ctypes.sizeof(entry)
    pid = os.getpid()
    ok = k32.Thread32First(snap, ctypes.byref(entry))
    while ok:
        if entry.owner == pid:
            out.add(entry.tid)
        ok = k32.Thread32Next(snap, ctypes.byref(entry))
    k32.CloseHandle(snap)
    return out


def lower(tids: set[int], level: int = LOWEST) -> int:
    if sys.platform != "win32":
        return 0
    k32 = ctypes.windll.kernel32
    k32.OpenThread.restype = wintypes.HANDLE
    done = 0
    for tid in tids:
        h = k32.OpenThread(THREAD_SET_INFORMATION, False, tid)
        if h:
            if k32.SetThreadPriority(h, level):
                done += 1
            k32.CloseHandle(h)
    return done


def current() -> int:
    return ctypes.windll.kernel32.GetCurrentThreadId() if sys.platform == "win32" else 0


def _cpu_ms(handle) -> float:
    c, e, k, u = (wintypes.FILETIME() for _ in range(4))
    if not ctypes.windll.kernel32.GetThreadTimes(handle, ctypes.byref(c), ctypes.byref(e), ctypes.byref(k), ctypes.byref(u)):
        return 0.0
    to = lambda f: ((f.dwHighDateTime << 32) | f.dwLowDateTime) / 10000.0
    return to(k) + to(u)


def demote_hot(exclude: set[int], seconds: float = 3.0, share: float = 0.08, level: int = LOWEST) -> int:
    import time

    if sys.platform != "win32":
        return 0
    k32 = ctypes.windll.kernel32
    k32.OpenThread.restype = wintypes.HANDLE
    access = THREAD_SET_INFORMATION | 0x0040
    handles = {}
    for tid in thread_ids() - exclude:
        h = k32.OpenThread(access, False, tid)
        if h:
            handles[tid] = (h, _cpu_ms(h))
    time.sleep(seconds)
    lowered = 0
    for tid, (h, t0) in handles.items():
        if (_cpu_ms(h) - t0) / (seconds * 1000.0) >= share and k32.SetThreadPriority(h, level):
            lowered += 1
        k32.CloseHandle(h)
    return lowered

from __future__ import annotations

import sys

_PAGEFILES = 18
_SIZE = 4096


def _windows() -> float:
    import ctypes
    from ctypes import wintypes as W

    class PageFile(ctypes.Structure):
        _fields_ = [("next", W.ULONG), ("total", W.ULONG), ("used", W.ULONG), ("peak", W.ULONG),
                    ("length", W.USHORT), ("room", W.USHORT), ("name", ctypes.c_void_p)]

    buf, size = ctypes.create_string_buffer(_SIZE), W.ULONG()
    if ctypes.WinDLL("ntdll").NtQuerySystemInformation(_PAGEFILES, buf, _SIZE, ctypes.byref(size)):
        raise OSError("page file state unavailable")
    total = used = at = 0
    while size.value:
        entry = PageFile.from_buffer(buf, at)
        total, used = total + entry.total, used + entry.used
        if not entry.next:
            break
        at += entry.next
    return 100.0 * used / total if total else 0.0


def percent() -> float:
    if sys.platform == "win32":
        try:
            return _windows()
        except Exception:
            return 0.0
    import psutil

    return float(psutil.swap_memory().percent)

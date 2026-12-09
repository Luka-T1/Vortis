from __future__ import annotations

import ctypes
import struct
import sys

_SYSTEM_PROCESS_INFORMATION = 5
_STATUS_INFO_LENGTH_MISMATCH = 0xC0000004 - (1 << 32)


def _windows() -> list[tuple[int, str, float, float]]:
    ntdll = ctypes.WinDLL("ntdll")
    query = ntdll.NtQuerySystemInformation
    query.restype = ctypes.c_long
    query.argtypes = [ctypes.c_ulong, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(ctypes.c_ulong)]
    size = 1 << 20
    while True:
        buf = ctypes.create_string_buffer(size)
        need = ctypes.c_ulong(0)
        status = query(_SYSTEM_PROCESS_INFORMATION, buf, size, ctypes.byref(need))
        if status == _STATUS_INFO_LENGTH_MISMATCH:
            size = max(size * 2, need.value + 65536)
            continue
        if status < 0:
            raise OSError(f"NtQuerySystemInformation failed: {status & 0xFFFFFFFF:#x}")
        break
    raw = buf.raw
    base = ctypes.addressof(buf)
    out = []
    off = 0
    while True:
        nxt = struct.unpack_from("<I", raw, off)[0]
        user, kernel = struct.unpack_from("<qq", raw, off + 40)
        length, _cap, ptr = struct.unpack_from("<HH4xQ", raw, off + 56)
        pid = struct.unpack_from("<Q", raw, off + 80)[0]
        working_set = struct.unpack_from("<Q", raw, off + 144)[0]
        if ptr and length:
            name = raw[ptr - base:ptr - base + length].decode("utf-16-le", "replace")
        else:
            name = "System Idle Process" if pid == 0 else "?"
        out.append((pid, name, (user + kernel) / 1e7, float(working_set)))
        if not nxt:
            return out
        off += nxt


def _portable(ps) -> list[tuple[int, str, float, float]]:
    out = []
    for p in ps.process_iter(["name", "memory_info", "cpu_times"]):
        info = p.info
        times = info.get("cpu_times")
        mem = info.get("memory_info")
        out.append((p.pid, str(info.get("name") or "?"),
                    (times.user + times.system) if times else 0.0,
                    float(mem.rss) if mem else 0.0))
    return out


def processes(ps=None) -> list[tuple[int, str, float, float]]:
    if sys.platform == "win32" and struct.calcsize("P") == 8:
        return _windows()
    if ps is None:
        import psutil as ps
    return _portable(ps)

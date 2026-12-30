"""
core/taskbar.py - the windows the Windows taskbar shows, front to back.

    taskbar_windows() -> [{"hwnd", "pid", "process", "title", "product", "minimized"}]

"product" is the program's own name for itself, read from its executable's
version information ("Opera GX Internet Browser", "Microsoft Word"), so a
program whose process name is not what people call it (WINWORD.EXE) can still
be found by name. The assistant's own windows and the desktop shell are left
out, and so are windows the taskbar does not show: invisible, cloaked
(another virtual desktop, a suspended store app), tool windows and owned ones
unless they ask to be on the taskbar. Minimised windows are included: this
answers "what is open", not "what is on the screen". Windows only; [] elsewhere.
Never raises.

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0.
"""
from __future__ import annotations

import sys

_PRODUCT_NAMES: dict[str, str] = {}


def _shell_pids() -> set[int]:
    """The processes that draw the desktop and the taskbar."""
    pids: set[int] = set()
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32")
        user32.FindWindowW.restype = wintypes.HWND
        user32.GetShellWindow.restype = wintypes.HWND
        for hwnd in (user32.GetShellWindow(), user32.FindWindowW("Shell_TrayWnd", None)):
            if hwnd:
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value:
                    pids.add(int(pid.value))
    except Exception:
        pass
    return pids


def product_name(exe_path: str) -> str:
    """FileDescription and ProductName of an executable, joined. "" when it
    has none. Cached per path."""
    if not exe_path:
        return ""
    if exe_path in _PRODUCT_NAMES:
        return _PRODUCT_NAMES[exe_path]
    found = ""
    try:
        import ctypes
        from ctypes import wintypes

        version = ctypes.WinDLL("version")
        size = version.GetFileVersionInfoSizeW(exe_path, None)
        if size:
            data = ctypes.create_string_buffer(size)
            if version.GetFileVersionInfoW(exe_path, 0, size, data):
                ptr, length = ctypes.c_void_p(), wintypes.UINT(0)
                pairs = []
                if version.VerQueryValueW(data, "\\VarFileInfo\\Translation",
                                          ctypes.byref(ptr), ctypes.byref(length)) and length.value >= 4:
                    words = (ctypes.c_ushort * (length.value // 2)).from_address(ptr.value)
                    pairs = [(words[i], words[i + 1]) for i in range(0, len(words) - 1, 2)]
                pairs += [(0x0409, 0x04B0), (0x0409, 0x04E4)]
                names: list[str] = []
                for lang, page in pairs:
                    for key in ("FileDescription", "ProductName"):
                        query = f"\\StringFileInfo\\{lang:04x}{page:04x}\\{key}"
                        if version.VerQueryValueW(data, query, ctypes.byref(ptr),
                                                  ctypes.byref(length)) and length.value:
                            value = ctypes.wstring_at(ptr.value, length.value).strip("\x00 ").strip()
                            if value and value not in names:
                                names.append(value)
                    if names:
                        break
                found = " / ".join(names)[:200]
    except Exception:
        found = ""
    _PRODUCT_NAMES[exe_path] = found
    return found


def taskbar_windows() -> list[dict]:
    if sys.platform != "win32":
        return []
    out: list[dict] = []
    try:
        import ctypes
        from ctypes import wintypes

        import psutil

        from core.screenview import is_own_pid

        user32 = ctypes.WinDLL("user32")
        try:
            dwm = ctypes.WinDLL("dwmapi")
        except Exception:
            dwm = None
        GWL_EXSTYLE, WS_EX_TOOLWINDOW, WS_EX_APPWINDOW, GW_OWNER = -20, 0x80, 0x40000, 4
        user32.GetWindow.restype = wintypes.HWND
        shell = _shell_pids()
        order: list = []
        callback = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)

        def visit(hwnd, _param):
            order.append(hwnd)
            return True

        user32.EnumWindows(callback(visit), 0)
        exes: dict[int, tuple[str, str]] = {}
        for hwnd in order:
            try:
                if not user32.IsWindowVisible(hwnd):
                    continue
                ex = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
                owned = bool(user32.GetWindow(hwnd, GW_OWNER))
                if (owned or ex & WS_EX_TOOLWINDOW) and not ex & WS_EX_APPWINDOW:
                    continue
                if dwm is not None:
                    cloaked = wintypes.DWORD(0)
                    dwm.DwmGetWindowAttribute(hwnd, 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
                    if cloaked.value:
                        continue
                length = user32.GetWindowTextLengthW(hwnd)
                buf = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buf, length + 1)
                title = buf.value or ""
                pid = wintypes.DWORD(0)
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                pid = int(pid.value)
                if not title.strip() or not pid or pid in shell or is_own_pid(pid):
                    continue
                if pid not in exes:
                    try:
                        proc = psutil.Process(pid)
                        exes[pid] = (proc.name(), "")
                        exes[pid] = (proc.name(), proc.exe())
                    except Exception:
                        exes.setdefault(pid, ("", ""))
                name, path = exes[pid]
                out.append({"hwnd": int(hwnd), "pid": pid, "process": name, "title": title,
                            "product": product_name(path),
                            "minimized": bool(user32.IsIconic(hwnd))})
            except Exception:
                continue
    except Exception:
        return out
    return out

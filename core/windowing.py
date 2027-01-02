from __future__ import annotations

import contextlib
import platform
import shutil
import subprocess
import time

_OS = platform.system()


def _windows_of(app: str) -> list[dict]:
    """The named application's windows, front to back (Windows), never the
    assistant's own. [] when it has none open."""
    from core import appidentity, taskbar
    # Never a window of the assistant's own process tree - which includes a
    # terminal it was started from: minimising that is harmless, closing it
    # ends the assistant.
    own = appidentity.own_pids()
    rows = [r for r in taskbar.taskbar_windows() if r.get("pid") not in own]
    if not app:
        return rows[:1]                        # the frontmost window that is not ours
    pids = {m.pid for m in appidentity.running(app) if not m.is_self}
    want = appidentity.fold(app)
    out = [r for r in rows if r.get("pid") in pids]
    if not out and want:
        # A program whose process name is not what people call it
        # ("Word" = WINWORD.EXE): its own product name, or the window's title
        # ("minimise the YouTube window").
        out = [r for r in rows
               if want in appidentity.fold(str(r.get("product") or ""))
               or want in appidentity.fold(str(r.get("process") or ""))
               or want in appidentity.fold(str(r.get("title") or ""))]
    return out


@contextlib.contextmanager
def dpi_aware():
    """Measure and move in physical pixels on this thread (per-monitor DPI
    aware v2), and put the thread back as it was afterwards.

    A thread that is not DPI aware is handed scaled ("virtualised") window
    rectangles by GetWindowRect while DWM's visible frame bounds are always
    physical, so on a 125 % or 150 % screen the two disagree and a half came
    out wrong. Qt makes the interface's own thread aware; a tool runs on a
    worker thread, so the context is set here for the call only."""
    old = None
    if _OS == "Windows":
        try:
            fn = ctypes.windll.user32.SetThreadDpiAwarenessContext
            fn.restype = ctypes.c_void_p
            fn.argtypes = [ctypes.c_void_p]
            old = fn(ctypes.c_void_p(-4))
        except Exception:
            old = None
    try:
        yield
    finally:
        if old:
            try:
                ctypes.windll.user32.SetThreadDpiAwarenessContext(ctypes.c_void_p(old))
            except Exception:
                pass


if _OS == "Windows":
    import ctypes
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    try:
        _dwm = ctypes.WinDLL("dwmapi")
    except OSError:
        _dwm = None
    _SW_MAXIMIZE, _SW_MINIMIZE, _SW_RESTORE = 3, 6, 9
    _SWP_NOZORDER, _SWP_NOACTIVATE = 0x0004, 0x0010

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    _user32.MonitorFromWindow.restype = wintypes.HMONITOR
    _user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]


def _rect(hwnd) -> tuple[int, int, int, int]:
    from ctypes import wintypes
    r = wintypes.RECT()
    _user32.GetWindowRect(hwnd, ctypes.byref(r))
    return r.left, r.top, r.right, r.bottom


def _frame_margins(hwnd) -> tuple[int, int, int, int]:
    """The invisible border Windows 10/11 draws around a window (left, top,
    right, bottom): placing GetWindowRect where you want the window leaves a
    gap of ~7 px. The visible frame comes from DWM."""
    if _dwm is None:
        return 0, 0, 0, 0
    from ctypes import wintypes
    vis = wintypes.RECT()
    if _dwm.DwmGetWindowAttribute(hwnd, 9, ctypes.byref(vis), ctypes.sizeof(vis)) != 0:
        return 0, 0, 0, 0
    l, t, r, b = _rect(hwnd)
    return vis.left - l, vis.top - t, r - vis.right, b - vis.bottom


def _monitors() -> list[tuple[int, int, int, int]]:
    """Work areas (without the taskbar) of every monitor, left to right."""
    found = []
    proc = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HMONITOR, wintypes.HDC,
                              ctypes.POINTER(wintypes.RECT), wintypes.LPARAM)

    def visit(hmon, _hdc, _rc, _p):
        info = _MONITORINFO()
        info.cbSize = ctypes.sizeof(_MONITORINFO)
        if _user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
            w = info.rcWork
            found.append((w.left, w.top, w.right, w.bottom))
        return True
    _user32.EnumDisplayMonitors(None, None, proc(visit), 0)
    return sorted(found, key=lambda r: (r[0], r[1]))


def _work_area(hwnd) -> tuple[int, int, int, int]:
    info = _MONITORINFO()
    info.cbSize = ctypes.sizeof(_MONITORINFO)
    _user32.GetMonitorInfoW(_user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info))
    w = info.rcWork
    return w.left, w.top, w.right, w.bottom


def _place(hwnd, area: tuple[int, int, int, int]) -> None:
    """Put the window's VISIBLE frame exactly on `area`. A maximised or
    minimised window is restored first, and Windows animates that: a move
    sent during the animation is overwritten by it (measured), so it waits,
    and places twice - the frame margins are only right once restored."""
    if _user32.IsZoomed(hwnd) or _user32.IsIconic(hwnd):
        _user32.ShowWindow(hwnd, _SW_RESTORE)
        time.sleep(0.35)
    l, t, r, b = area
    for _ in range(2):
        ml, mt, mr, mb = _frame_margins(hwnd)
        _user32.SetWindowPos(hwnd, None, l - ml, t - mt, (r - l) + ml + mr, (b - t) + mt + mb,
                             _SWP_NOZORDER | _SWP_NOACTIVATE)
        time.sleep(0.1)


def _monitor_index(hwnd, monitors) -> int:
    l, t, r, b = _rect(hwnd)
    cx, cy = (l + r) // 2, (t + b) // 2
    for i, (ml, mt, mr, mb) in enumerate(monitors):
        if ml <= cx < mr and mt <= cy < mb:
            return i
    return 0


def _win_do(action: str, hwnd, monitor: str = "") -> tuple[bool, str]:
    """(it happened, what to say). Read back after the change."""
    if action == "minimize":
        _user32.ShowWindow(hwnd, _SW_MINIMIZE)
        time.sleep(0.25)
        return bool(_user32.IsIconic(hwnd)), "minimized"
    if action == "maximize":
        _user32.ShowWindow(hwnd, _SW_MAXIMIZE)
        time.sleep(0.25)
        return bool(_user32.IsZoomed(hwnd)), "maximized"
    if action == "restore":
        _user32.ShowWindow(hwnd, _SW_RESTORE)
        time.sleep(0.25)
        return not _user32.IsIconic(hwnd) and not _user32.IsZoomed(hwnd), "restored"
    if action == "focus":
        from core import appidentity
        appidentity.raise_hwnd(int(hwnd))
        time.sleep(0.25)
        return int(_user32.GetForegroundWindow() or 0) == int(hwnd), "brought to the front"
    if action in ("snap_left", "snap_right"):
        l, t, r, b = _work_area(hwnd)
        mid = (l + r) // 2
        area = (l, t, mid, b) if action == "snap_left" else (mid, t, r, b)
        _place(hwnd, area)
        time.sleep(0.25)
        ml, mt, mr, mb = _frame_margins(hwnd)
        wl, wt, wr, wb = _rect(hwnd)
        got = (wl + ml, wt + mt, wr - mr, wb - mb)
        ok = all(abs(a - b) <= 8 for a, b in zip(got, area))
        return ok, "on the left half" if action == "snap_left" else "on the right half"
    if action == "move_to_monitor":
        monitors = _monitors()
        if len(monitors) < 2:
            return False, "there is only one monitor"
        here = _monitor_index(hwnd, monitors)
        want = str(monitor or "next").strip().lower()
        if want in ("next", "other", "second", ""):
            target = (here + 1) % len(monitors)
        elif want in ("previous", "prev"):
            target = (here - 1) % len(monitors)
        elif want.isdigit() and 1 <= int(want) <= len(monitors):
            target = int(want) - 1
        else:
            return False, f"there is no monitor '{monitor}' (this computer has {len(monitors)}, numbered left to right)"
        if target == here:
            return True, f"already on monitor {here + 1}"
        was_max = bool(_user32.IsZoomed(hwnd))
        sl, st, sr, sb = monitors[here]
        tl, tt, tr, tb = monitors[target]
        wl, wt, wr, wb = _rect(hwnd)
        # The same place on the other screen, scaled to its size, and kept on it.
        fx = (wl - sl) / max(1, sr - sl)
        fy = (wt - st) / max(1, sb - st)
        w = min(wr - wl, tr - tl)
        h = min(wb - wt, tb - tt)
        x = max(tl, min(tl + int(fx * (tr - tl)), tr - w))
        y = max(tt, min(tt + int(fy * (tb - tt)), tb - h))
        _user32.ShowWindow(hwnd, _SW_RESTORE)
        _user32.SetWindowPos(hwnd, None, x, y, w, h, _SWP_NOZORDER | _SWP_NOACTIVATE)
        if was_max:
            _user32.ShowWindow(hwnd, _SW_MAXIMIZE)
        time.sleep(0.3)
        return _monitor_index(hwnd, _monitors()) == target, f"on monitor {target + 1}"
    return False, f"no window action called {action!r}"


def _linux_ids(app: str) -> list[str]:
    from core import appidentity
    out = subprocess.run(["wmctrl", "-lp"], capture_output=True, text=True, timeout=5).stdout
    pids = {m.pid for m in appidentity.running(app) if not m.is_self} if app else set()
    own = appidentity.own_pids()
    ids = []
    for line in out.splitlines():
        parts = line.split(None, 4)
        if len(parts) < 3 or not parts[2].isdigit():
            continue
        pid = int(parts[2])
        if pid in own:
            continue
        title = parts[4] if len(parts) > 4 else ""
        if not app or pid in pids or appidentity.fold(app) in appidentity.fold(title):
            ids.append(parts[0])
    return ids


def _linux_do(action: str, wid: str, monitor: str = "") -> tuple[bool, str]:
    run = lambda *a: subprocess.run(list(a), capture_output=True, timeout=5).returncode == 0
    if action == "minimize":
        return run("xdotool", "windowminimize", wid), "minimized"
    if action == "maximize":
        return run("wmctrl", "-i", "-r", wid, "-b", "add,maximized_vert,maximized_horz"), "maximized"
    if action == "restore":
        return run("wmctrl", "-i", "-r", wid, "-b", "remove,maximized_vert,maximized_horz"), "restored"
    if action == "focus":
        return run("wmctrl", "-i", "-a", wid), "brought to the front"
    if action in ("snap_left", "snap_right"):
        geo = subprocess.run(["xdotool", "getdisplaygeometry"], capture_output=True, text=True,
                             timeout=5).stdout.split()
        if len(geo) != 2:
            return False, "the screen size could not be read"
        w, h = int(geo[0]), int(geo[1])
        x = 0 if action == "snap_left" else w // 2
        run("wmctrl", "-i", "-r", wid, "-b", "remove,maximized_vert,maximized_horz")
        return run("wmctrl", "-i", "-r", wid, "-e", f"0,{x},0,{w // 2},{h}"), \
            "on the left half" if action == "snap_left" else "on the right half"
    return False, "moving a window to another monitor is not supported on this system yet"


def _mac_do(action: str, app: str) -> tuple[bool, str]:
    if not app:
        return False, "on macOS, say which application"
    name = app.replace('"', "")
    scripts = {
        "minimize": f'tell application "System Events" to set value of attribute "AXMinimized" '
                    f'of every window of process "{name}" to true',
        "restore": f'tell application "System Events" to set value of attribute "AXMinimized" '
                   f'of every window of process "{name}" to false',
        "focus": f'tell application "{name}" to activate',
        "maximize": f'tell application "Finder" to set b to bounds of window of desktop\n'
                    f'tell application "{name}" to set bounds of front window to b',
        "snap_left": f'tell application "Finder" to set b to bounds of window of desktop\n'
                     f'tell application "{name}" to set bounds of front window to '
                     f'{{item 1 of b, item 2 of b, (item 3 of b) div 2, item 4 of b}}',
        "snap_right": f'tell application "Finder" to set b to bounds of window of desktop\n'
                      f'tell application "{name}" to set bounds of front window to '
                      f'{{(item 3 of b) div 2, item 2 of b, item 3 of b, item 4 of b}}',
    }
    if action not in scripts:
        return False, "moving a window to another monitor is not supported on macOS yet"
    ok = subprocess.run(["osascript", "-e", scripts[action]], capture_output=True,
                        timeout=10).returncode == 0
    return ok, {"minimize": "minimized", "restore": "restored", "focus": "brought to the front",
                "maximize": "maximized", "snap_left": "on the left half",
                "snap_right": "on the right half"}[action]


def focus(app: str) -> bool:
    if _OS == "Windows":
        rows = _windows_of(app)
        if not rows:
            return False
        with dpi_aware():
            return _win_do("focus", rows[0]["hwnd"])[0]
    if _OS == "Darwin":
        return _mac_do("focus", app)[0]
    if not (shutil.which("wmctrl") and shutil.which("xdotool")):
        return False
    ids = _linux_ids(app)
    return bool(ids) and _linux_do("focus", ids[0])[0]

"""Whether an application's window is really on the screen, read back from Windows."""
from __future__ import annotations

import re
import sys
import time

FRONT, BEHIND, MINIMIZED, MISSING = "front", "behind", "minimized", "missing"
FRAME_HOST = "applicationframehost.exe"
SHELL = "explorer.exe"
SHARED = (FRAME_HOST, SHELL)
OWN = "Vortis"
SETTLE_S = 0.3
READ_BACK_S = 0.6
SPLASH_S = 1.5
BROWSERS = ("chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "firefox.exe", "vivaldi.exe")
WEB_APP_HOSTS = {"chrome.exe": ("googlechrome", "chromium"), "msedge.exe": ("microsoftedge",), "brave.exe": ("brave",)}


def supported() -> bool:
    return sys.platform == "win32"


def windows() -> list[dict]:
    from core import taskbar

    folders = _folders() if supported() else []
    seen = {r["hwnd"] for r in folders}
    return [r for r in taskbar.taskbar_windows() if r["hwnd"] not in seen] + folders


def _folders() -> list[dict]:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    user32.FindWindowExW.restype = wintypes.HWND
    user32.FindWindowExW.argtypes = [wintypes.HWND, wintypes.HWND, wintypes.LPCWSTR, wintypes.LPCWSTR]
    out: list[dict] = []
    hwnd = None
    while len(out) < 50:
        hwnd = user32.FindWindowExW(None, hwnd, "CabinetWClass", None)
        if not hwnd:
            break
        if user32.IsWindowVisible(wintypes.HWND(hwnd)):
            out.append({"hwnd": int(hwnd), "pid": _pid_of(int(hwnd)), "process": SHELL, "title": _title(int(hwnd)),
                        "product": "File Explorer", "minimized": _minimized(int(hwnd))})
    return out


def _title(hwnd: int) -> str:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    text = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(wintypes.HWND(hwnd), text, 512)
    return text.value


def label(row: dict) -> str:
    process = str(row.get("process") or "")
    if process.lower() == FRAME_HOST:
        return str(row.get("title") or "").rsplit(" - ", 1)[-1].strip()
    for part in str(row.get("product") or "").split(" / "):
        if part.strip() and "operating system" not in part.lower():
            return part.strip()
    return process[:-4] if process.lower().endswith(".exe") else process


def _says(name: str, text: str) -> bool:
    """Whether whole words of the text, side by side, spell the folded name."""
    from core import appidentity

    words = [w for w in (appidentity.fold(w) for w in re.split(r"[^\w]+", text)) if w]
    return any("".join(words[i:j]) == name for i in range(len(words)) for j in range(i + 1, len(words) + 1))


def _another_program(names, row: dict) -> bool:
    """Whether the system lists this window's program under a name of its own, next to the one asked for:
    WordPad is not Word, Visual Studio Code is not Visual Studio."""
    from core import appidentity, installed_apps

    listed = {appidentity.fold(name) for name in installed_apps.names_read()}
    asked = {appidentity.fold(n or "") for n in names}
    return appidentity.fold(label(row)) in listed - asked and bool(asked & listed)


def _signs(text: str) -> str:
    return re.sub(r"[^+#]", "", text)


def _web_app(row: dict) -> bool:
    """Whether a browser shows this window as a program of its own: its title does not name the browser."""
    from core import appidentity

    host = WEB_APP_HOSTS.get(str(row.get("process") or "").lower())
    title = appidentity.fold(str(row.get("title") or ""))
    return bool(host and title) and not any(name in title for name in host)


def _names_it(names, row: dict, new: bool) -> bool:
    from core import appidentity

    process = str(row.get("process") or "")
    bare = process[:-4] if process.lower().endswith(".exe") else process
    stem = appidentity.fold(bare)
    title = str(row.get("title") or "")
    said = [f for f in (appidentity.fold(n or "") for n in names) if f]
    if _web_app(row):
        return any(name == appidentity.fold(title) or (new and _says(name, title)) for name in said)
    if _another_program(names, row):
        return False
    same = [n for n in names if stem in appidentity.spelling_variants(n or "")]
    if same:
        return any(_signs(n) == _signs(bare) for n in same)
    if row.get("product") == "File Explorer" and appidentity.fold(title.rsplit(" - ", 1)[0]) in said:
        return True
    by_title = new and process.lower() not in (*BROWSERS, SHELL)
    for name in said:
        if name in (appidentity.fold(title), appidentity.fold(label(row))):
            return True
        if process.lower() == FRAME_HOST or len(name) < 3:
            continue
        if _says(name, str(row.get("product") or "")) or (by_title and _says(name, title)):
            return True
        if not row.get("product") and min(len(name), len(stem)) >= 4 and (stem.startswith(name) or name.startswith(stem)):
            return True
    return False


def find(names, rows: list[dict] | None = None, before: set[int] | None = None) -> list[dict]:
    rows = windows() if rows is None else rows
    return [r for r in rows if _names_it(names, r, before is not None and r["hwnd"] not in before)]


def foreground() -> int:
    if not supported():
        return 0
    import ctypes

    user32 = ctypes.WinDLL("user32")
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    return int(user32.GetForegroundWindow() or 0)


def _pid_of(hwnd: int) -> int:
    import ctypes
    from ctypes import wintypes

    pid = wintypes.DWORD(0)
    ctypes.WinDLL("user32").GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    return int(pid.value)


def _exists(hwnd: int) -> bool:
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32")
    return bool(user32.IsWindow(wintypes.HWND(hwnd)) and user32.IsWindowVisible(wintypes.HWND(hwnd)))


def _minimized(hwnd: int) -> bool:
    import ctypes
    from ctypes import wintypes

    return bool(ctypes.WinDLL("user32").IsIconic(wintypes.HWND(hwnd)))


def _brief(hwnd: int) -> bool:
    """Whether the window looks like a splash or an updater: it can be neither resized nor minimized."""
    import ctypes
    from ctypes import wintypes

    resizable, minimizes = 0x40000, 0x20000
    return not ctypes.WinDLL("user32").GetWindowLongW(wintypes.HWND(hwnd), -16) & (resizable | minimizes)


def _shared(row: dict) -> bool:
    return str(row.get("process") or "").lower() in SHARED


def is_front(row: dict) -> bool:
    front = foreground()
    if front == row["hwnd"]:
        return True
    return bool(front) and not _shared(row) and _pid_of(front) == row["pid"]


def in_front(rows: list[dict] | None = None) -> str:
    """The name of the application the user is looking at, "" when there is none."""
    front = foreground()
    if not front:
        return ""
    from core.screenview import is_own_pid

    pid = _pid_of(front)
    if is_own_pid(pid):
        return OWN
    rows = windows() if rows is None else rows
    row = next((r for r in rows if r["hwnd"] == front), None) or next(
        (r for r in rows if r["pid"] == pid and not _shared(r)), None)
    return label(row) if row else ""


def state(row: dict) -> str:
    if not _exists(row["hwnd"]):
        return MISSING
    if _minimized(row["hwnd"]):
        return MINIMIZED
    return FRONT if is_front(row) else BEHIND


def bring_forward(row: dict) -> str:
    from core import appidentity

    if state(row) != FRONT:
        appidentity.raise_hwnd(row["hwnd"])
        until = time.monotonic() + READ_BACK_S
        while time.monotonic() < until and state(row) not in (FRONT, MISSING):
            time.sleep(0.05)
    return state(row)


def show(names) -> tuple[str, dict | None]:
    """Bring an already open window of the application forward. -> (state, window)."""
    rows = find(names)
    if not rows:
        return MISSING, None
    row = next((r for r in rows if not r.get("minimized")), rows[0])
    return bring_forward(row), row


def wait_for(names, before: set[int], front_before: int, timeout: float, poll: float = 0.2) -> tuple[str, dict | None]:
    """Wait for a window of the application that was not there before, or an older one the launch
    brought forward, and read where it ended up.
    It is raised only while the user has not moved on to another program."""
    until = time.monotonic() + timeout
    while True:
        front = foreground()
        rows = find(names, before=before - {front} if front != front_before else before)
        row = next((r for r in rows if r["hwnd"] not in before), rows[0] if rows else None)
        if row is not None:
            time.sleep(SPLASH_S if row["hwnd"] not in before and _brief(row["hwnd"]) else SETTLE_S)
            now = state(row)
            if now != MISSING:
                return (bring_forward(row) if now != FRONT and _may_raise(front_before) else now), row
        if time.monotonic() >= until:
            return MISSING, None
        time.sleep(poll)


def _may_raise(front_before: int) -> bool:
    from core.screenview import is_own_pid

    front = foreground()
    if not front or front == front_before:
        return True
    return is_own_pid(_pid_of(front))

from __future__ import annotations

import sys
import time

_WIN = sys.platform == "win32"

SETS = {
    "browser": [
        ("NEW TAB", "ctrl+t"), ("CLOSE TAB", "ctrl+w"), ("REOPEN TAB", "ctrl+shift+t"),
        ("NEXT TAB", "ctrl+tab"), ("FIND", "ctrl+f"), ("ADDRESS", "ctrl+l"),
    ],
    "explorer": [
        ("NEW FOLDER", "ctrl+shift+n"), ("SEARCH", "ctrl+e"), ("ADDRESS", "ctrl+l"),
        ("UP", "alt+up"), ("REFRESH", "f5"), ("PROPERTIES", "alt+enter"),
    ],
    "inventor": [
        ("HOME VIEW", "f6"), ("PREVIOUS VIEW", "f5"), ("ORBIT", "f4"),
        ("UNDO", "ctrl+z"), ("REDO", "ctrl+y"), ("SAVE", "ctrl+s"),
    ],
    "code": [
        ("COMMANDS", "ctrl+shift+p"), ("OPEN FILE", "ctrl+p"), ("TERMINAL", "ctrl+`"),
        ("SEARCH", "ctrl+shift+f"), ("SAVE", "ctrl+s"), ("COMMENT", "ctrl+/"),
    ],
    "office": [
        ("SAVE", "ctrl+s"), ("UNDO", "ctrl+z"), ("FIND", "ctrl+f"),
        ("NEW", "ctrl+n"), ("PRINT", "ctrl+p"), ("BOLD", "ctrl+b"),
    ],
    "mail": [
        ("NEW MAIL", "ctrl+shift+m"), ("SEARCH", "ctrl+e"), ("REPLY", "ctrl+r"),
        ("FORWARD", "ctrl+f"), ("DELETE", "delete"),
    ],
    "media": [
        ("PLAY", "media_play"), ("NEXT", "media_next"), ("PREVIOUS", "media_prev"),
        ("MUTE", "media_mute"), ("VOLUME UP", "volume_up"), ("VOLUME DOWN", "volume_down"),
    ],
    "notepad": [
        ("SAVE", "ctrl+s"), ("FIND", "ctrl+f"), ("REPLACE", "ctrl+h"),
        ("UNDO", "ctrl+z"), ("SELECT ALL", "ctrl+a"), ("NEW TAB", "ctrl+n"),
    ],
    "default": [
        ("COPY", "ctrl+c"), ("PASTE", "ctrl+v"), ("UNDO", "ctrl+z"),
        ("SAVE", "ctrl+s"), ("SCREENSHOT", "win+shift+s"), ("DESKTOP", "win+d"),
    ],
}

APPS = {
    "chrome": "browser", "msedge": "browser", "opera": "browser", "firefox": "browser",
    "brave": "browser", "vivaldi": "browser",
    "explorer": "explorer",
    "inventor": "inventor",
    "code": "code", "cursor": "code", "devenv": "code", "pycharm64": "code",
    "winword": "office", "excel": "office", "powerpnt": "office",
    "outlook": "mail", "olk": "mail", "thunderbird": "mail",
    "spotify": "media", "vlc": "media", "wmplayer": "media",
    "notepad": "notepad",
}

TITLES = {
    "browser": "BROWSER", "explorer": "FILES", "inventor": "INVENTOR", "code": "EDITOR",
    "office": "OFFICE", "mail": "MAIL", "media": "MEDIA", "notepad": "NOTEPAD", "default": "APP",
}

_VK = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "tab": 0x09, "enter": 0x0D,
    "delete": 0x2E, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27, "esc": 0x1B,
    "`": 0xC0, "/": 0xBF, "media_play": 0xB3, "media_next": 0xB0, "media_prev": 0xB1,
    "media_mute": 0xAD, "volume_up": 0xAF, "volume_down": 0xAE,
}
for _i in range(1, 13):
    _VK[f"f{_i}"] = 0x6F + _i

_state = {"hwnd": 0, "exe": ""}


def classify(exe: str) -> str:
    return APPS.get((exe or "").lower().removesuffix(".exe"), "default")


def items(kind: str) -> list:
    return SETS.get(kind, SETS["default"])


def parse(combo: str) -> list:
    keys = []
    for part in combo.lower().split("+"):
        if part in _VK:
            keys.append(_VK[part])
        elif len(part) == 1 and part.isalnum():
            keys.append(ord(part.upper()))
        else:
            raise ValueError(f"unknown key {part!r}")
    return keys


def _foreground() -> tuple:
    import ctypes
    from ctypes import wintypes

    import psutil

    hwnd = ctypes.windll.user32.GetForegroundWindow()
    if not hwnd:
        return 0, ""
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    try:
        return hwnd, psutil.Process(pid.value).name().lower()
    except Exception:
        return 0, ""


def track(own_pids: set) -> str:
    if not _WIN:
        return classify(_state["exe"])
    try:
        import ctypes
        from ctypes import wintypes

        hwnd, exe = _foreground()
        if hwnd and exe:
            pid = wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value not in own_pids and not exe.startswith(("python", "pythonw", "vortis")):
                _state["hwnd"], _state["exe"] = hwnd, exe
    except Exception:
        pass
    return classify(_state["exe"])


def current() -> str:
    return classify(_state["exe"])


def send(combo: str) -> bool:
    if not _WIN:
        return False
    import ctypes

    from core import send_guard

    keys = parse(combo)
    if _VK["enter"] in keys and send_guard.sends_things(_state["exe"]):
        return False
    u32 = ctypes.windll.user32
    hwnd = _state["hwnd"]
    if hwnd:
        if u32.IsIconic(hwnd):
            u32.ShowWindow(hwnd, 9)
        u32.SetForegroundWindow(hwnd)
        time.sleep(0.12)
    # The window asked for may not have come to the front: the keys go to the one that has.
    if any(send_guard.sends_things(p, t) for p, t in send_guard.windows_touched() or [("whatsapp", "")]):
        return False
    for k in keys:
        u32.keybd_event(k, 0, 0, 0)
    for k in reversed(keys):
        u32.keybd_event(k, 0, 2, 0)
    return True


def run(label: str) -> bool:
    for name, combo in items(current()):
        if name == label:
            return send(combo)
    return False

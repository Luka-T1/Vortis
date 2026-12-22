from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLAG = "VORTIS_SEND_ENABLED"
ENV_FILES = (ROOT / ".env", Path.home() / ".vortis" / "cloud-keys.env")


class SendBlocked(RuntimeError):
    pass


def _file_value() -> str:
    for path in ENV_FILES:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            key, sep, value = line.partition("=")
            if sep and key.strip() == FLAG:
                return value.strip().strip("\"'")
    return ""


def under_test() -> bool:
    return "pytest" in sys.modules or bool(os.environ.get("PYTEST_CURRENT_TEST"))


def switch_reason() -> str:
    value = os.environ.get(FLAG) or _file_value()
    if value.strip() != "1":
        return f"sending is switched off ({FLAG} is not 1), nothing was sent"
    return ""


def ui_reason() -> str:
    if under_test():
        return "sending through the real interface is disabled while tests run, nothing was sent"
    return switch_reason()


EDITORS = frozenset({"code.exe", "code - insiders.exe", "cursor.exe", "devenv.exe", "pycharm64.exe",
                     "idea64.exe", "webstorm64.exe", "clion64.exe", "rider64.exe", "sublime_text.exe",
                     "notepad++.exe", "windsurf.exe", "zed.exe", "notepad.exe"})
TERMINALS = frozenset({"windowsterminal.exe", "wt.exe", "cmd.exe", "powershell.exe", "pwsh.exe",
                       "conhost.exe", "openconsole.exe", "alacritty.exe", "wezterm-gui.exe",
                       "mintty.exe", "bash.exe", "wsl.exe"})
HANDS_BLOCKED = ("Blokirano: kucanje i klikovi su dozvoljeni samo u editoru koda i terminalu, "
                 "ništa nije otkucano ni pritisnuto. "
                 "Read the text to the user instead and do not try another tool for this.")


def hands_window_allowed(process: str, title: str = "") -> bool:
    """Whether typing or clicking may reach this window while sending is off:
    only a code editor or a terminal, and never anything that shows a chat."""
    name = str(process or "").strip().lower()
    if not name:
        return False
    if not name.endswith(".exe"):
        name += ".exe"
    if is_messaging(name, title):
        return False
    return name in EDITORS or name in TERMINALS


def _window_info(hwnd) -> tuple[str, str] | None:
    import ctypes
    from ctypes import wintypes

    import psutil

    if not hwnd:
        return None
    pid = wintypes.DWORD()
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    title = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetWindowTextW(hwnd, title, 256)
    return psutil.Process(pid.value).name().lower(), title.value.lower()


def windows_touched(point: tuple[int, int] | None = None) -> list[tuple[str, str]]:
    """(process, title) of the window that gets keys and, for a click, of the
    top-level window under the point. Empty when it cannot be read."""
    if sys.platform != "win32":
        return []
    try:
        import ctypes
        from ctypes import wintypes

        u = ctypes.windll.user32
        u.WindowFromPoint.argtypes = [wintypes.POINT]
        u.WindowFromPoint.restype = wintypes.HWND
        u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        u.GetAncestor.restype = wintypes.HWND
        handles = [u.GetForegroundWindow()]
        if point is not None:
            pt = wintypes.POINT(int(point[0]), int(point[1]))
            handles.append(u.GetAncestor(u.WindowFromPoint(pt), 2))
        found = [_window_info(h) for h in handles]
    except Exception:
        return []
    if any(item is None for item in found):
        return []
    return found


def hands_reason(point: tuple[int, int] | None = None,
                 windows: list[tuple[str, str]] | None = None) -> str:
    """Why typing or clicking must not happen now, or "" when it may. With
    sending switched off only a code editor or a terminal may be touched,
    and real windows are never read or touched while tests run."""
    if not switch_reason():
        return ""
    if windows is None:
        if under_test():
            return HANDS_BLOCKED
        windows = windows_touched(point)
    if windows and all(hands_window_allowed(p, t) for p, t in windows):
        return ""
    return HANDS_BLOCKED


def strict_hands_reason() -> str:
    """For tools whose target window is not the one in front (a browser page,
    a control found on the screen): blocked whenever sending is off."""
    return HANDS_BLOCKED if switch_reason() else ""


def require_ui() -> None:
    reason = ui_reason()
    if reason:
        raise SendBlocked(reason)


TEST_FLAG = "VORTIS_SEND_TEST"
SELF_MARKS = ("(you)", "(ti)", "(vi)", "message yourself", "poruka sebi")


def self_chat_only() -> bool:
    return (os.environ.get(TEST_FLAG) or "").strip() != "0"


def is_self_chat(header: str) -> bool:
    text = " ".join(str(header or "").lower().split())
    return any(mark in text for mark in SELF_MARKS)


UNVERIFIED_PLATFORMS = {"telegram": "Telegram", "signal": "Signal", "discord": "Discord"}


def blind_platform_reason(platform: str) -> str:
    key = " ".join(str(platform or "").lower().split())
    name = UNVERIFIED_PLATFORMS.get(key)
    if name is None:
        return ""
    return (f"sending to {name} is blocked: its open chat is never verified against the "
            "recipient before typing, so nothing was sent")


MESSAGING_PROCESSES = ("whatsapp", "telegram", "signal", "discord", "slack", "teams", "ms-teams",
                       "messenger", "viber", "wechat", "skype", "zalo", "kakaotalk")
MESSAGING_TITLES = ("whatsapp", "messenger", "telegram", "discord", "slack", "viber", "wechat",
                    "skype", "microsoft teams", "kakaotalk")


def is_messaging(process: str, title: str = "") -> bool:
    name = str(process or "").lower().removesuffix(".exe")
    if any(name == m or name.startswith(m) for m in MESSAGING_PROCESSES):
        return True
    return any(mark in str(title or "").lower() for mark in MESSAGING_TITLES)


def messaging_reason(process: str, title: str = "") -> str:
    """Why a click on this window is refused: sending is off and the window is
    a messaging app or a page of one (the air mouse could press Send)."""
    if is_messaging(process, title) and switch_reason():
        return (f"clicking in a messaging app is blocked while sending is off ({FLAG} is not 1), "
                "nothing was clicked")
    return ""

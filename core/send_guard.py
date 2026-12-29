from __future__ import annotations

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLAG = "VORTIS_SEND_ENABLED"
ENV_FILES = (ROOT / ".env", Path.home() / ".vortis" / "cloud-keys.env")


class SendBlocked(RuntimeError):
    pass


def _file_value(name: str = FLAG) -> str:
    for path in ENV_FILES:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            key, sep, value = line.partition("=")
            if sep and key.strip() == name:
                return value.strip().strip("\"'")
    return ""


def switch_file(path) -> bool:
    """A file that holds the switches: only the user writes it, never a tool."""
    return Path(str(path)).name.lower() in {p.name for p in ENV_FILES} | {".env", "cloud-keys.env"}


def under_test() -> bool:
    return "pytest" in sys.modules or bool(os.environ.get("PYTEST_CURRENT_TEST"))


def switch_reason() -> str:
    value = os.environ.get(FLAG) or _file_value()
    if value.strip() != "1":
        return f"sending is switched off ({FLAG} is not 1), nothing was sent"
    return ""


SOCIAL_FLAG = "VORTIS_SOCIAL_SEND"
SOCIAL_NETWORKS = ("x", "linkedin")


def social_reason(network: str) -> str:
    """Why a click may not publish on this network, or "" when it may. SOCIAL_FLAG names the
    networks (x, or x,linkedin) and opens nothing else: messages, mail and clicks in other
    windows stay under FLAG."""
    if network in SOCIAL_NETWORKS:
        value = os.environ.get(SOCIAL_FLAG) or _file_value(SOCIAL_FLAG)
        if network in {part.strip().lower() for part in value.split(",")}:
            return ""
    if switch_reason():
        return f"publishing on {network} is switched off ({SOCIAL_FLAG} does not name it), nothing was sent"
    return ""


# Networks where a mistake is not acceptable. No switch, setting or click opens them: a name
# leaves this list only by a change of this file, after the whole sending path has been proven
# on the less important networks and the user has said so.
LOCKED_NETWORKS = ("whatsapp", "email", "discord", "telegram", "signal", "messenger")


def locked_reason(platform: str) -> str:
    """Why nothing at all, not even a prepared text, goes to this network."""
    from core import outbox

    kind = outbox.canon(platform).replace(" ", "")
    if any(name in kind for name in LOCKED_NETWORKS):
        return ("sending there is locked in the code and no switch opens it, nothing was sent. Show the user "
                "the text on the screen so he can copy it, and do not try another way")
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
        return never_touch_reason(point, windows)
    if windows is None:
        if under_test():
            return HANDS_BLOCKED
        windows = windows_touched(point)
    if windows and all(hands_window_allowed(p, t) for p, t in windows):
        return ""
    return HANDS_BLOCKED


def strict_hands_reason() -> str:
    """For tools whose target window is not the one in front (a browser page,
    a control found on the screen): blocked whenever sending is off, and in a
    messaging or mail window whatever the switch says."""
    return HANDS_BLOCKED if switch_reason() else never_touch_reason()


def require_ui() -> None:
    reason = ui_reason()
    if reason:
        raise SendBlocked(reason)


SELF_WORDS = frozenset({"ja", "meni", "mene", "sebi", "sebe", "samom sebi", "sam sebi", "licno", "licne beleske",
                        "beleske", "me", "myself", "self", "you", "personal notes", "notes to self", "note to self"})
SELF_TITLE = re.compile(r"^\S.*\((?:you|ti|vi)\)$", re.IGNORECASE)
CLICK_ONLY = ("outbox", "operator-", "linked-", "social")


def gesture_may_confirm(key: str) -> bool:
    """A hand gesture can be misread, so it never approves anything that
    sends, publishes, changes an account or runs a command."""
    return not str(key or "").startswith(CLICK_ONLY)


def is_self_title(title: str) -> bool:
    """WhatsApp marks the user's own chat with "(You)" at the end of its title."""
    return bool(SELF_TITLE.match(" ".join(str(title or "").split())))


def to_self(platform: str, to: str) -> bool:
    """Whether this message is for the user's own chat or own mailbox. The words
    only decide if it may go on: the address itself is always the stored one."""
    from core import gmail_self, outbox, whatsapp_self

    kind = outbox.canon(platform)
    if kind not in ("whatsapp", "email"):
        return False
    raw = str(to or "").strip()
    if " ".join(outbox.fold(raw).split()) in SELF_WORDS:
        return True
    if kind == "whatsapp":
        number = whatsapp_self.own_number()
        return bool(number) and whatsapp_self.digits(raw) == number
    account = gmail_self.account()
    return bool(account) and raw.lower() == account


def recipient_reason(platform: str, to: str) -> str:
    """Why this recipient is refused, whatever the switch says."""
    from core import outbox

    locked = locked_reason(platform)
    if locked:
        return locked
    kind = outbox.canon(platform).replace(" ", "")
    if ("whatsapp" in kind or kind == "email") and not to_self(platform, to):
        return ("WhatsApp and mail go only to the user himself, everybody else is blocked, nothing was sent. "
                "Show him the text on the screen so he can copy it")
    return ""


UNVERIFIED_PLATFORMS = {"telegram": "Telegram", "signal": "Signal", "discord": "Discord",
                        "messenger": "Messenger"}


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


MAIL_PROCESSES = ("outlook", "olk", "hxoutlook", "hxmail", "thunderbird", "mailbird")
MAIL_TITLES = ("gmail", "outlook", "proton mail", "yahoo mail", "thunderbird")
MESSAGE_SCHEMES = ("whatsapp", "whatsapp-consumer", "mailto", "ms-outlook", "outlookmail", "tg", "sgnl", "sms",
                   "smsto", "tel", "viber", "skype", "msteams", "slack", "discord", "fb-messenger")
MESSAGE_HOSTS = ("whatsapp.com", "wa.me", "messenger.com", "telegram.org", "telegram.me", "t.me", "discord.com",
                 "slack.com", "teams.microsoft.com", "teams.live.com")
MESSAGE_COMMAND = re.compile(
    r"send-mailmessage|net\.mail|smtp|mailkit|outlook\.application|sendkeys|keybd_event|sendinput|pyautogui|"
    r"mailto:|whatsapp|wa\.me|gmail", re.IGNORECASE)


CODE_SUFFIXES = (".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".sh", ".ps1", ".psm1", ".bat", ".cmd", ".vbs", ".rb", ".php")
CODE_SENDS = re.compile(
    MESSAGE_COMMAND.pattern + r"|sendmail|nodemailer|twilio|pywinauto|pynput|pywhatkit|import\s+keyboard|robotjs|"
    r"api\.telegram\.org|discord|slack", re.IGNORECASE)
RUNS_WHEN_OPENED = frozenset(CODE_SUFFIXES) | {".exe", ".com", ".scr", ".msi", ".vbe", ".jse", ".wsf", ".wsh", ".hta",
                                               ".lnk", ".url", ".reg", ".jar", ".ahk", ".au3", ".pif", ".cpl"}


def code_reason(paths) -> str:
    """Why these files are not run: one of them could send a message or a mail,
    or press keys in other programs. A file that cannot be read counts as one."""
    for path in paths:
        path = Path(path)
        if path.suffix.lower() not in CODE_SUFFIXES or not path.exists():
            continue
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            text = "smtp"
        if CODE_SENDS.search(text):
            return (f"Refused: {path.name} could send a message or a mail, or press keys in other apps, so it was "
                    "not run. The user can read it and run it himself.")
    return ""


def sends_things(process: str, title: str = "") -> bool:
    """A messaging or mail window. A code editor or terminal is not one because
    of a file name in its title."""
    name = str(process or "").strip().lower()
    stem = name.removesuffix(".exe")
    if any(stem == m or stem.startswith(m) for m in MESSAGING_PROCESSES + MAIL_PROCESSES):
        return True
    if stem + ".exe" in EDITORS | TERMINALS:
        return False
    low = str(title or "").lower()
    return any(mark in low for mark in MESSAGING_TITLES + MAIL_TITLES)


NEVER_TOUCH = ("Blokirano: u aplikaciji za poruke ili mejl Vortis ne kuca i ne klikće, ni kad je slanje uključeno. "
               "Ništa nije otkucano ni pritisnuto. Do not try another tool for this.")


def never_touch_reason(point: tuple[int, int] | None = None,
                       windows: list[tuple[str, str]] | None = None) -> str:
    """Why typing or clicking is refused whatever the switch says: the window
    in front, or the one under the point, can send messages, or cannot be read."""
    if windows is None:
        if under_test() or sys.platform != "win32":
            return ""
        windows = windows_touched(point)
    if windows and not any(sends_things(p, t) for p, t in windows):
        return ""
    return NEVER_TOUCH


def message_link(target: str) -> bool:
    """An address that opens a message to somebody (whatsapp:, mailto:, wa.me)."""
    from urllib.parse import urlsplit

    text = str(target or "").strip().lower()
    scheme, sep, _rest = text.partition(":")
    if sep and scheme in MESSAGE_SCHEMES:
        return True
    return message_site(text) and bool(re.search(r"wa\.me|/send|t\.me|[?&](?:text|phone)=", text)) or (
        urlsplit(text if "://" in text else "https://" + text).hostname == "mail.google.com"
        and bool(re.search(r"[?&](?:view=cm|to=)|compose", text)))


def message_site(url: str) -> bool:
    """A web page from which a message or a mail can be sent."""
    from core import mailguard

    host = mailguard.host(url)
    return mailguard.is_mail(url) or any(host == h or host.endswith("." + h) for h in MESSAGE_HOSTS)


def search_is_open() -> bool:
    """Whether Windows itself has the keyboard after the Win key. Without this
    the name of an app, and Enter, would go to whatever chat was in front."""
    seen = windows_touched()
    return bool(seen) and seen[0][0] in ("searchhost.exe", "searchapp.exe", "searchui.exe",
                                         "startmenuexperiencehost.exe")


def messaging_reason(process: str, title: str = "") -> str:
    """Why a hand gesture may not click in this window: it is a messaging or
    mail app, where a wrong click could press Send."""
    if is_messaging(process, title) or sends_things(process, title):
        return "clicking in a messaging or mail app is always blocked, nothing was clicked"
    return ""

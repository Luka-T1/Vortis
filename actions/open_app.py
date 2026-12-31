"""
Vortis action — open an application, and know whether it actually opened.

WHAT WAS WRONG WITH THIS FILE
    It answered "Opened Spotify." whenever its launcher returned True, and on
    Windows the launcher returned True immediately after

        subprocess.Popen(app_name, shell=True)

    which succeeds because a SHELL started — not because an application did. A
    misspelling, an app that was never installed, an installer that moved:
    every one of them produced "Opened Spotify.", said out loud, while nothing
    appeared on screen.

    The same line was also a command injection. `shutil.which(name.split(".")[0])`
    passed "notepad.exe & whoami" because `which("notepad")` succeeds, and the
    whole string then went to a shell unquoted. Verified before it was changed.

WHAT IT DOES NOW
    * No shell, anywhere. Executables are resolved to a path and started as an
      argument vector; URI schemes go through the OS handler.
    * On Windows it watches for a WINDOW of the application, brings it forward
      and reads back whether it really is in front (core/appwindow.py). A
      process alone is not `done`: from the user's chair nothing opened.
      Elsewhere a new process answering to the name is the evidence.
    * It waits a moment for that, so a quick program gets one true sentence.
      A slow one is answered `started`, and how it ended is said afterwards.

WHY IT IS NOT A LIST OF APPLICATIONS
    Nothing here knows in advance what exists. Verification asks the running
    machine what appeared; matching compares against whatever is running. The
    alias map in core/appidentity.py covers the handful of names that differ
    BETWEEN OPERATING SYSTEMS and restricts nothing — every other name falls
    through untouched, which is what makes software nobody here has heard of
    work exactly as well as the software we have.
"""
import os
import platform
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Optional

from core import appidentity, appwindow, installed_apps, outcome
from core.lazyimport import LazyModule, installed
from memory.config_manager import get_assistant_name

_PYAUTOGUI = installed("pyautogui")
pyautogui = LazyModule("pyautogui")

_SYSTEM = platform.system()          # "Windows" | "Darwin" | "Linux"

# How long to keep watching for the application to appear. Chosen from the two
# ends of the range rather than the middle: a text editor is up in a fraction
# of a second, a game launcher can take ten, and a limit that suits the first
# reports the second as broken.
_LAUNCH_TIMEOUT = 12.0
_ANSWER_WAIT = 2.5

# Nothing here is a keyword list. The Start-Menu / Spotlight fallback types the
# name and presses Enter, which is what a person does, and works in every
# language the desktop is running in.
_SEARCH_SETTLE = 0.8


# ─────────────────────────────────────────────────────────────────────────────
#  Per-OS launching — no shell on any path
# ─────────────────────────────────────────────────────────────────────────────
def _from_catalog(app_name: str) -> Optional[bool]:
    """Start the program the system's own list has under this name: True
    started, False listed but would not start, None not in the list (or no
    list could be read)."""
    app = installed_apps.find(app_name)
    if app is None:
        return None
    print(f"[open_app] {app_name!r} is {app.name!r} in the system's list")
    return installed_apps.launch(app)


def _last_resort(app_name: str) -> bool:
    """The desktop's search box - ONLY when the system's list of programs
    could not be read at all. With a list, a name it does not have is not a
    program here, and the search box would turn it into a web search
    (beta 2026-10-13: Enter opened the browser on "calculatorapp.exe")."""
    if installed_apps.catalog():
        return False
    return _desktop_search(app_name)


def _desktop_search(app_name: str) -> bool:
    """Type the name into the desktop's own search and press Enter.

    The last resort, and the only one that reaches Store apps, shortcuts and
    anything else with no executable on PATH. It is also the one that cannot be
    verified from its own return value — which is fine, because nothing here is
    trusted on its own any more; the process table decides.
    """
    if not _PYAUTOGUI:
        return False
    try:
        if _SYSTEM == "Darwin":
            pyautogui.hotkey("command", "space")
        else:
            pyautogui.press("win")
        time.sleep(_SEARCH_SETTLE)
        from core import send_guard
        if _SYSTEM == "Windows" and not send_guard.search_is_open():
            print("[open_app] the Windows search did not open, nothing was typed")
            return False
        # Characters, not US-layout key presses: pyautogui.write sends the key
        # a US keyboard would use, so on another layout "-", ":" and others
        # arrive as different characters. core/screenact types Unicode on
        # every platform, whatever the layout.
        from core import screenact
        typed = screenact.type_text(app_name)
        if not typed.ok:
            pyautogui.write(app_name, interval=0.05)
        time.sleep(_SEARCH_SETTLE)
        if _SYSTEM == "Windows" and not send_guard.search_is_open():
            print("[open_app] the Windows search closed, Enter was not pressed")
            return False
        pyautogui.press("enter")
        return True
    except Exception as exc:
        print(f"[open_app] desktop search failed: {exc}")
        return False


def _launch_windows(app_name: str) -> bool:
    """-> was a launch REQUESTED successfully. Never 'did it open'.

    Three routes, none of them a shell:

      1. an executable on PATH, started as a one-element argument vector. The
         old code passed the raw string with shell=True, which is what let
         "notepad.exe & whoami" run two things.
      2. a URI scheme such as `ms-settings:` — handed to the OS handler with
         os.startfile, which is what the shell would have called anyway,
         without a command line for anything to be appended to.
      3. the Start Menu, typed like a person would.
    """
    from core import send_guard
    if re.search(r"[\\/]", app_name) and Path(app_name).suffix.lower() in send_guard.RUNS_WHEN_OPENED \
            or app_name.lower().startswith(("file:", "search-ms:", "javascript:")):
        print(f"[open_app] {app_name!r} is a file, not an app, and is not run")
        return False
    resolved = shutil.which(app_name)
    if resolved:
        try:
            subprocess.Popen(
                [resolved],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception as exc:
            print(f"[open_app] Popen failed for {resolved!r}: {exc}")

    # A scheme, not a path: "ms-settings:", "spotify:", "steam://run/...".
    # Checked before ":" appears anywhere else — a Windows path has one too,
    # at index 1, and that is a file, not a scheme.
    # A scheme is a letter, then letters, digits, "+", "-" or "." (RFC 3986).
    # The old test (isalnum) refused "ms-settings:" for its hyphen, so "open
    # Settings" typed the address into the Start search instead - where it
    # arrived as "sm-settings" (beta 2026-10-12).
    scheme, _, rest = app_name.partition(":")
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9+.\-]+", scheme or "") and (rest or app_name.endswith(":")):
        try:
            os.startfile(app_name)               # noqa: S606 — no shell involved
            return True
        except Exception as exc:
            print(f"[open_app] startfile failed for {app_name!r}: {exc}")

    listed = _from_catalog(app_name)
    if listed is not None:
        return listed
    return _last_resort(app_name)


def _launch_macos(app_name: str) -> bool:
    for candidate in (app_name, f"{app_name}.app"):
        try:
            result = subprocess.run(
                ["open", "-a", candidate], capture_output=True, timeout=8
            )
            if result.returncode == 0:
                return True
        except Exception:
            pass

    binary = shutil.which(app_name) or shutil.which(app_name.lower())
    if binary:
        try:
            subprocess.Popen(
                [binary], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return True
        except Exception:
            pass

    listed = _from_catalog(app_name)
    if listed is not None:
        return listed
    return _last_resort(app_name)


_LINUX_TERMINALS = [
    "x-terminal-emulator", "gnome-terminal", "konsole", "xfce4-terminal",
    "xterm", "lxterminal", "mate-terminal", "tilix", "alacritty", "kitty",
]


def _launch_linux(app_name: str) -> bool:
    # "terminal" means whichever one this distribution actually ships.
    if app_name in ("x-terminal-emulator", "gnome-terminal", "terminal"):
        for term in _LINUX_TERMINALS:
            path = shutil.which(term)
            if not path:
                continue
            try:
                subprocess.Popen(
                    [path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
                )
                return True
            except Exception:
                continue

    binary = (
        shutil.which(app_name)
        or shutil.which(app_name.lower())
        or shutil.which(app_name.lower().replace(" ", "-"))
        or shutil.which(app_name.lower().replace(" ", "_"))
    )
    if binary:
        try:
            subprocess.Popen(
                [binary], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
            )
            return True
        except Exception:
            pass

    for name in (
        app_name.lower(),
        app_name.lower().replace(" ", "-"),
        app_name.lower().replace(" ", ""),
    ):
        try:
            result = subprocess.run(
                ["gtk-launch", name], capture_output=True, timeout=5
            )
            if result.returncode == 0:
                return True
        except FileNotFoundError:
            break
        except Exception:
            pass

    try:
        result = subprocess.run(
            ["xdg-open", app_name], capture_output=True, timeout=5
        )
        if result.returncode == 0:
            return True
    except Exception:
        pass

    listed = _from_catalog(app_name)
    if listed is not None:
        return listed
    return _last_resort(app_name)


_LAUNCHERS = {
    "Windows": _launch_windows,
    "Darwin": _launch_macos,
    "Linux": _launch_linux,
}


# ─────────────────────────────────────────────────────────────────────────────
#  HUD helpers — no-ops without a player, exactly as the whatsapp plugins do
# ─────────────────────────────────────────────────────────────────────────────
def _log(player, message: str) -> None:
    if player:
        try:
            player.write_log(message)
        except Exception:
            pass


def _say(player, instruction: str) -> None:
    if player and hasattr(player, "request_say"):
        try:
            player.request_say(instruction)
        except Exception:
            pass


# ─────────────────────────────────────────────────────────────────────────────
#  Launch + verify, off the conversation's thread
# ─────────────────────────────────────────────────────────────────────────────
class _Report:
    """Who tells the user how the launch ended: the tool's own answer while it
    is still waiting, a separate announcement afterwards. Never both."""

    def __init__(self):
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._line = ""
        self._left = False

    def finish(self, line: str) -> bool:
        with self._lock:
            self._line = line
            self._ready.set()
            return not self._left

    def wait(self, seconds: float) -> str:
        self._ready.wait(seconds)
        with self._lock:
            self._left = not self._ready.is_set()
            return self._line


def _where(state: str, row: dict) -> dict:
    """The facts about a window that was found, as it was read back."""
    if state == appwindow.FRONT:
        return {"window_open": True, "in_front": True, "verified": True}
    if state == appwindow.MINIMIZED:
        return {"window_open": True, "in_front": False, "minimized": True, "verified": True}
    ahead = appwindow.in_front()
    return {"window_open": True, "in_front": False,
            "in_front_now": ahead if ahead != appwindow.label(row) else None, "verified": True}


def _show_self(spoken: str) -> str:
    """Asked to open the assistant itself: bring its own window forward. "" when that is not what was asked."""
    from core import instance

    own = {appidentity.fold(appwindow.OWN), appidentity.fold(get_assistant_name())}
    if appidentity.fold(spoken) not in own or not instance.signal_running("show"):
        return ""
    until = time.monotonic() + 1.0
    while time.monotonic() < until and appwindow.in_front([]) != appwindow.OWN:
        time.sleep(0.05)
    shown = appwindow.in_front([]) == appwindow.OWN
    return outcome.done("open_app", app=spoken, already_running=True, in_front=shown,
                        in_front_now=None if shown else appwindow.in_front() or None)


def _finish(player, report: _Report, spoken: str, line: str, trouble: str = "") -> None:
    if trouble:
        _log(player, f"{get_assistant_name()}: {trouble}")
    if not report.finish(line) and not _said_offline(player, spoken, line):
        _say(player, "The application you were opening for the user: "
                     f"{line} Tell the user this result now, in one short sentence in "
                     "their own language, and nothing that is not in it.")


def _said_offline(player, spoken: str, line: str) -> bool:
    """With no live session the result is spoken on this computer, in the fixed local words."""
    say = getattr(player, "say_offline", None)
    if not callable(say):
        return False
    from core.basics import service
    try:
        return say(service.opened(spoken, line)) is True
    except Exception as exc:
        print(f"[open_app] offline announcement failed: {exc}")
        return False


def _launch_and_verify(player, spoken: str, launcher_name: str, before: set[int],
                       names: list[str], windows: set[int], front: int, report: _Report) -> None:
    try:
        launcher = _LAUNCHERS[_SYSTEM]
        requested = launcher(launcher_name)
        if not requested and launcher_name.lower() != spoken.lower():
            requested = launcher(spoken)

        if appwindow.supported():
            state, row = appwindow.wait_for(names, windows, front, _LAUNCH_TIMEOUT)
            if row is not None:
                _log(player, f"{get_assistant_name()}: {appwindow.label(row)} is open.")
                _finish(player, report, spoken, outcome.done(
                    "open_app", app=spoken, matched=appwindow.label(row), **_where(state, row)))
                return
            running = appidentity.wait_for_launch(spoken, before, timeout=0.1)
            if running is not None:
                why = f"{spoken} started, but no window of it appeared within {int(_LAUNCH_TIMEOUT)} seconds"
                _finish(player, report, spoken, outcome.unverified("open_app", why, app=spoken, window_open=False), why)
                return
        else:
            running = appidentity.wait_for_launch(spoken, before, timeout=_LAUNCH_TIMEOUT)
            if running is not None:
                _log(player, f"{get_assistant_name()}: {running.label} is open.")
                _finish(player, report, spoken, outcome.done(
                    "open_app", app=spoken, matched=running.label, process_started=True))
                return

        if not requested:
            why = (f"{spoken} could not be started - nothing on this system answers to that name, "
                   "so it may not be installed")
            _finish(player, report, spoken, outcome.failed("open_app", why, app=spoken), why)
            return
        why = (f"{spoken} was asked to start but no window of it appeared within {int(_LAUNCH_TIMEOUT)} "
               "seconds - it may be slow to load, or not installed under that name")
        _finish(player, report, spoken, outcome.unverified("open_app", why, app=spoken, window_open=False), why)
    except Exception as exc:
        print(f"[open_app] {type(exc).__name__}: {exc}")
        why = f"opening {spoken} failed - {exc}"
        _finish(player, report, spoken, outcome.failed("open_app", why, app=spoken), why)


# ─────────────────────────────────────────────────────────────────────────────
#  Entry point
# ─────────────────────────────────────────────────────────────────────────────
def open_app(parameters=None, response=None, player=None,
             session_memory=None) -> str:
    spoken = ((parameters or {}).get("app_name") or "").strip()
    if not spoken:
        return outcome.failed("open_app", "no application name was given")
    from core import send_guard
    if send_guard.message_link(spoken):
        return outcome.failed("open_app", "links that open a message to somebody are not opened from here")

    if _SYSTEM not in _LAUNCHERS:
        return outcome.failed(
            "open_app", f"this operating system ({_SYSTEM}) is not supported",
            app=spoken,
        )

    if appwindow.supported() and (own := _show_self(spoken)):
        return own
    windows = {r["hwnd"] for r in appwindow.windows()} if appwindow.supported() else set()
    front = appwindow.foreground()

    # Already open? Then there is nothing to launch and nothing to wait for,
    # and saying so is more useful than a second copy. This is also the one
    # branch that can answer `done` immediately, because the evidence is
    # already in hand rather than somewhere in the next ten seconds.
    #
    # include_self, unlike the close path, and for the opposite reason. There
    # the assistant's own processes must never be a TARGET; here the question
    # is only "is this already running", and it is already running whether the
    # process belongs to us or not. Without this, asking to open the very
    # application the assistant lives inside reports `started` and goes off to
    # launch a second copy of it — seen exactly that way, against a packaged
    # build whose siblings the close guard had just learnt to protect.
    if not _startable(appidentity.launcher_name(spoken)) and not _startable(spoken):
        # No spelling of it is installed: the name may be in another language
        # than the system's, or a description. The system's own list decides,
        # before anything is looked for or started under the wrong name.
        meant = installed_apps.find_by_meaning(spoken)
        if meant is not None:
            print(f"[open_app] {spoken!r} means {meant.name!r} on this system")
            spoken = meant.name
    listed = installed_apps.find(spoken)
    names = [spoken] + ([listed.name] if listed is not None else [])
    if appwindow.supported():
        state, row = appwindow.show(names)
        if row is not None and state != appwindow.MISSING:
            _log(player, f"{get_assistant_name()}: {appwindow.label(row)} was already open.")
            return outcome.done("open_app", app=spoken, matched=appwindow.label(row),
                                already_running=True, **_where(state, row))
    existing = [] if appwindow.supported() else appidentity.running(spoken, include_self=True)
    if existing and listed is not None:
        # The system lists a program by this name, so "already running" means
        # THAT program's process - not any window whose title has the words in
        # it. Measured: "system settings" found a browser tab titled "system
        # settings - Search" and brought the browser forward.
        variants = appidentity.spelling_variants(spoken)
        existing = [m for m in existing
                    if any(appidentity._score(q, m.name, []) > 0 for q in variants)]
    if existing:
        best = existing[0]
        # ALREADY RUNNING IS NOT ALREADY DONE.
        #
        # This branch used to report "it was already open" and stop. That is
        # true and useless: an application running behind three other windows
        # is not on the user's screen, nothing changed when they asked, and
        # from where they are sitting the assistant did not open anything.
        # Reported as a bug in exactly those words — "it does not even open
        # applications" — with WhatsApp and Edge both running in the tray.
        #
        # Clicking a taskbar icon for a running app raises its window. So does
        # this. When there is no window to raise — a background service, or an
        # app that has gone to the tray — focus() says so and the launcher runs
        # below, which is what brings a tray app back.
        # Try every candidate, not just the best-scoring one.
        #
        # A modern application is many processes and only one of them owns the
        # window. Ranking puts the exact name match first, and on Windows that
        # is routinely a background service: measured here, `WhatsApp` and
        # `msedge` both scored 100 on processes with no window at all, so
        # focusing "the best match" focused nothing and the branch gave up.
        #
        # Store apps are the harder half of the same thing — their window
        # belongs to ApplicationFrameHost, not to the app's own process — which
        # is why failing all of these falls through to the launcher rather than
        # reporting failure. Typing the name into the Start Menu raises a
        # running Store app, and that is the path that ends up serving them.
        for candidate in existing[:8]:
            if appidentity.focus(candidate):
                _log(player, f"{get_assistant_name()}: {candidate.label} brought to the front.")
                return outcome.done(
                    "open_app", app=spoken, matched=candidate.label,
                    already_running=True, focused=True, verified=True,
                )
        print(f"[open_app] {best.label} is running but no window could be "
              f"raised — launching it instead, which is what brings back an "
              f"app that is only in the tray.")

    launcher_name = appidentity.launcher_name(spoken)
    if not _startable(launcher_name) and not _startable(spoken):
        # Said now, not twelve seconds later: the caller (a person, or the
        # screen agent deciding its next step) can choose a listed program
        # or another way at once.
        near = installed_apps.closest(spoken)
        return outcome.failed(
            "open_app", f"no program called {spoken!r} is installed here"
            + (f"; the closest names the system lists: {', '.join(near)}" if near else "")
            # Measured upstream: given a near list, the model opened a
            # similar-sounding program and claimed it was the one asked for.
            + ". Never open a different program instead. If the name was a "
              "nickname or a description, try once more with the program's real "
              "name from that list; otherwise tell the user",
            app=spoken)
    before = appidentity.snapshot()
    report = _Report()
    _log(player, f"{get_assistant_name()}: Opening {spoken}…")

    threading.Thread(
        target=_launch_and_verify,
        args=(player, spoken, launcher_name, before, names, windows, front, report),
        daemon=True, name=f"open-app-{spoken[:20]}",
    ).start()

    return report.wait(_ANSWER_WAIT) or outcome.started("open_app", app=spoken)


def _startable(name: str) -> bool:
    """Can this name be started at all: on the PATH, a URI scheme, in the
    system's list of programs - or no list could be read (then the desktop's
    search is tried, as before)."""
    if not name:
        return False
    if shutil.which(name):
        return True
    scheme, _, rest = name.partition(":")
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9+.\-]+", scheme or "") and (rest or name.endswith(":")):
        return True
    if _SYSTEM == "Linux" and name in ("x-terminal-emulator", "gnome-terminal", "terminal"):
        return True
    if _SYSTEM == "Darwin":
        return True                    # `open -a` knows names the folders do not show
    return not installed_apps.catalog() or installed_apps.find(name) is not None


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "open_app",
    # `brief` keeps only what decides BETWEEN tools - which is the browser
    # trap, measured to produce a second Chrome profile and a profile picker.
    "brief": ("Opens an application on this computer — the app itself, nothing "
              "inside it. A web page or anything in the browser is browser_control "
              "alone; opening the browser here first launches it twice. To CLOSE "
              "an app use computer_control with action='close_app'."),
    "description": (
        "Opens an application on this computer — and only that. Use it when "
        "the user wants a program opened and nothing more. When they also want "
        "something DONE in it after it opens (add a cube in Blender, make a "
        "playlist, change a setting, show them how to do something there), that "
        "is NOT this tool: call operate once with the whole request — it "
        "opens the program itself and then does the rest by looking at the "
        "screen. Put the application's name in 'app_name' exactly as the user "
        "said it. "
        "The answer says what was read back from the screen: window_open and "
        "in_front. Tell the user exactly that in one short sentence: in_front=true "
        "- it is open and in front of them; in_front=false - it is open but NOT in "
        "front, and in_front_now is the program that is. On status=started say only "
        "that it is opening, never that it is open; the result follows separately "
        "and you then tell it. Never say you opened something without calling this "
        "tool. "
        "To CLOSE an application use computer_control with action='close_app', "
        "not this tool. "
        "DO NOT use this tool to reach a WEB PAGE. 'open Chrome and go to "
        "YouTube', 'open YouTube', 'search the web' are all browser_control "
        "alone - it opens the browser itself. Calling open_app for the browser "
        "first and browser_control after it launches the browser TWICE, the "
        "second copy on a different profile, which is what puts a 'Who's using "
        "Chrome?' picker on the screen. Use this tool only when the user wants "
        "the application and nothing in it."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "app_name": {
                "type": "STRING",
                "description": (
                    "The application's REAL name, not the user's shorthand. "
                    "Expand abbreviations and nicknames before passing them: "
                    "'wp' or 'whats' is 'WhatsApp', 'ig' is 'Instagram', 'vs "
                    "code' is 'Visual Studio Code'. A two-letter fragment "
                    "matches the wrong program - 'wp' finds WPS Office. A name "
                    "said in the user's language is the program's own name on "
                    "this system - usually its English name - not a translation "
                    "of it. Any application on the machine works; there is no "
                    "fixed list."
                ),
            }
        },
        "required": ["app_name"],
    },
    "handler": open_app,
}

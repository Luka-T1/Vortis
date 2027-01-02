"""
actions/window_control.py - an application's windows, by its name: minimise,
maximise, restore, snap to a half, bring to the front, move to another
monitor, the sound of one app, and closing everything but what the user keeps.

WHY THESE ARE NOT KEYBOARD SHORTCUTS
    computer_settings used to do "minimise" as Win+Down and "snap left" as
    Win+Left: a chord sent to whichever window had focus. While somebody is
    talking to the assistant that is very often the assistant itself. And
    "minimise Spotify" could not say WHICH window. So here the user names the
    application ("put Opera on the left"); its own windows are found (never
    the assistant's), the change is made to those windows and read back
    afterwards: a window that did not move is reported as not moved.

    With no application named, "this window" is the frontmost window that is
    NOT the assistant's.

WHERE IT WORKS
    Windows: all of it, through the window manager itself (any number of
    monitors, any scaling; the invisible resize border Windows 10/11 adds is
    taken into account, so a half really is a half). Linux (X11): with wmctrl
    and xdotool installed. macOS: through System Events (minimise, maximise,
    halves, front). What a system cannot do is said, not pretended.

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0.
"""
from __future__ import annotations

import shutil

from core import outcome
from core.windowing import _OS, _linux_do, _linux_ids, _mac_do, _win_do, _windows_of, dpi_aware

_ACTIONS = ("list", "check", "focus", "minimize", "maximize", "restore", "snap_left", "snap_right",
            "move_to_monitor", "volume", "close_others")


# ── finding the windows ───────────────────────────────────────────────────────


def _label(row: dict) -> str:
    """What to call it out loud: the program's own name ("Microsoft Word"),
    unless that is a generic label of the system's ("Microsoft Windows
    Operating System" for Notepad) - then the program file's name."""
    product = str(row.get("product") or "")
    process = str(row.get("process") or "").removesuffix(".exe").removesuffix(".EXE")
    if not product or "operating system" in product.lower():
        return process or product or "the window"
    return product


# ── Windows: the window manager itself ────────────────────────────────────────


# ── Linux (X11): wmctrl / xdotool ─────────────────────────────────────────────


# ── macOS: System Events ──────────────────────────────────────────────────────


# ── one app's sound (Windows) ─────────────────────────────────────────────────

def _app_volume(app: str, value) -> str:
    if _OS != "Windows":
        return outcome.failed("window_control", "one app's volume can be set on Windows only; "
                                                "computer_settings sets the whole system's")
    if not app:
        return outcome.ask("window_control", "which app's sound")
    from core import appidentity
    from pycaw.pycaw import AudioUtilities
    pids = {m.pid for m in appidentity.running(app) if not m.is_self}
    want = appidentity.fold(app)
    sessions = [s for s in AudioUtilities.GetAllSessions()
                if s.Process and (s.Process.pid in pids or want in appidentity.fold(s.Process.name()))]
    if not sessions:
        return outcome.failed("window_control", f"{app} is not playing any sound right now, "
                                                f"so it has no volume to set", app=app)
    v = str(value if value is not None else "").strip().lower()
    for s in sessions:
        vol = s.SimpleAudioVolume
        if v in ("mute", "off", "0"):
            vol.SetMute(1, None)
        elif v in ("unmute", "on"):
            vol.SetMute(0, None)
        else:
            try:
                level = max(0, min(100, int(float(v.rstrip("%")))))
            except ValueError:
                return outcome.ask("window_control", "what level (0-100), mute or unmute")
            vol.SetMute(0, None)
            vol.SetMasterVolume(level / 100.0, None)
    got = sessions[0].SimpleAudioVolume
    return outcome.done("window_control", app=app, muted=bool(got.GetMute()),
                        volume=round(got.GetMasterVolume() * 100), verified=True)


# ── closing all but what the user keeps ───────────────────────────────────────

def _close_others(keep: list[str]) -> str:
    """Every open application except the ones named (and the assistant, and
    the desktop): put on screen to confirm first - closing many programs at
    once is not something to do on a misheard word - then closed politely one
    by one (computer_control._close_app: their own close, so unsaved work asks
    to be saved)."""
    if _OS != "Windows":
        return outcome.failed("window_control", "closing everything else is supported on Windows only")
    from core import appidentity, confirm, taskbar
    folded = [appidentity.fold(k) for k in keep if str(k).strip()]
    own = appidentity.own_pids()
    apps: dict[str, str] = {}
    for row in taskbar.taskbar_windows():
        if row.get("pid") in own:
            continue                           # the assistant, and what it runs in
        name = _label(row)
        names = appidentity.fold(f"{row.get('product', '')} {row.get('process', '')}")
        if any(k and k in names for k in folded):
            continue
        apps.setdefault(appidentity.fold(name), name)
    if not apps:
        return outcome.done("window_control", closed="nothing - no other apps are open")
    listed = ", ".join(sorted(apps.values()))

    def run() -> str:
        from actions.computer_control import _close_app
        results = [f"{n}: {_close_app(n)[:80]}" for n in sorted(apps.values())]
        return "; ".join(results)

    return confirm.request(key="close_others", title=f"Close {len(apps)} apps",
                           detail=f"{listed} (kept: {', '.join(keep) or 'nothing'})", run=run)


def _check(app: str) -> str:
    """Is the application open, and is it what the user is looking at. Changes nothing."""
    from core import appwindow, installed_apps
    if not appwindow.supported():
        return outcome.failed("window_control", "checking windows is supported on Windows only")
    everything = appwindow.windows()
    front = appwindow.in_front(everything) or "nothing"
    if not app:
        return outcome.done("window_control", in_front_now=front)
    listed = installed_apps.known(app)
    rows = appwindow.find([app] + ([listed.name] if listed else []), everything)
    states = [appwindow.state(r) for r in rows]
    if not rows or all(s == appwindow.MISSING for s in states):
        return outcome.done("window_control", app=app, window_open=False, in_front_now=front)
    shown = appwindow.FRONT in states
    return outcome.done("window_control", app=app, matched=appwindow.label(rows[0]), window_open=True, in_front=shown,
                        minimized=all(s in (appwindow.MINIMIZED, appwindow.MISSING) for s in states),
                        in_front_now=front)


# ── the tool ──────────────────────────────────────────────────────────────────

def window_control(parameters: dict, player=None, **_ignored) -> str:
    p = parameters or {}
    action = str(p.get("action") or "").strip().lower()
    app = str(p.get("app") or p.get("app_name") or "").strip()
    if action not in _ACTIONS:
        return outcome.failed("window_control", f"there is no action {action or '(empty)'!r}",
                              valid_actions=", ".join(_ACTIONS))
    try:
        if action == "volume":
            return _app_volume(app, p.get("value"))
        if action == "close_others":
            keep = p.get("keep") or []
            if isinstance(keep, str):
                keep = [k.strip() for k in keep.replace(" and ", ",").split(",")]
            return _close_others(list(keep))
        if action == "list":
            if _OS != "Windows":
                return outcome.failed("window_control", "listing windows is supported on Windows only")
            from core import appwindow
            rows = appwindow.windows()
            return outcome.done("window_control", open=", ".join(
                f"{_label(r)}{' (minimized)' if r.get('minimized') else ''}" for r in rows[:20]) or "nothing",
                in_front=appwindow.in_front(rows) or "nothing")
        if action == "check":
            return _check(app)
        if _OS == "Darwin":
            ok, said = _mac_do(action, app)
            return outcome.done("window_control", app=app, now=said) if ok else \
                outcome.failed("window_control", said, app=app)
        if _OS == "Linux":
            if not (shutil.which("wmctrl") and shutil.which("xdotool")):
                return outcome.failed("window_control", "this needs wmctrl and xdotool installed "
                                                        "(sudo apt install wmctrl xdotool)")
            ids = _linux_ids(app)
            if not ids:
                return outcome.failed("window_control", f"no open window of {app or 'any app'} was found", app=app)
            ok, said = _linux_do(action, ids[0], str(p.get("monitor") or ""))
            return outcome.done("window_control", app=app, now=said) if ok else \
                outcome.failed("window_control", said, app=app)

        rows = _windows_of(app)
        if not rows:
            return outcome.failed("window_control",
                                  f"{app} has no open window" if app else "there is no window to act on "
                                  "(the assistant's own are never touched)", app=app)
        done, failed = [], []
        # Minimise / maximise / restore act on every window of the app the user
        # named; the rest on its front window.
        targets = rows if action in ("minimize", "maximize", "restore") and app else rows[:1]
        with dpi_aware():
            for row in targets:
                ok, said = _win_do(action, row["hwnd"], str(p.get("monitor") or ""))
                (done if ok else failed).append(said)
        who = _label(rows[0])
        if done and not failed:
            return outcome.done("window_control", app=who, now=done[0], windows=len(done), verified=True)
        if done:
            return outcome.unverified("window_control", f"{len(done)} of {len(targets)} windows are "
                                      f"{done[0]}; the others did not change", app=who)
        return outcome.failed("window_control", f"{who} is not {failed[0]} - the window did not "
                              f"change" if failed[0] in ("minimized", "maximized", "restored",
                              "brought to the front", "on the left half", "on the right half")
                              else failed[0], app=who)
    except Exception as e:                                          # noqa: BLE001
        return outcome.failed("window_control", f"{type(e).__name__}: {e}", app=app)


TOOL = {
    "name": "window_control",
    "description": (
        "An application's WINDOWS, by the app's name: minimize, maximize, restore, "
        "snap_left / snap_right (half the screen), focus (bring to the front), "
        "move_to_monitor (monitor: 'next', 'previous' or a number, left to right), "
        "list (what is open, and which one is in front), check (is the app open, and is "
        "it in front of the user - for 'did it open', 'is it in front', 'what am I "
        "looking at'; never answer those from memory). Also volume: ONE app's own sound (value 0-100, 'mute', "
        "'unmute') - 'turn Spotify down', 'mute Discord'; the whole computer's volume is "
        "computer_settings. And close_others: close every open app except those in "
        "'keep' ('close everything except Spotify') - it asks the user on screen first. "
        "Put the app in 'app' as the user said it; leave it out for 'this window' (the "
        "frontmost that is not the assistant). Use this - not keyboard shortcuts - for "
        "any window request. Opening an app is open_app; closing ONE app is "
        "computer_control action='close_app'. 'done' was checked on screen; 'failed' "
        "means it did not happen - say so."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": list(_ACTIONS),
                       "description": " | ".join(_ACTIONS)},
            "app": {"type": "STRING", "description": "The application, as the user named it"},
            "monitor": {"type": "STRING", "description": "For move_to_monitor: next | previous | 1, 2, 3..."},
            "value": {"type": "STRING", "description": "For volume: 0-100, mute or unmute"},
            "keep": {"type": "ARRAY", "items": {"type": "STRING"},
                     "description": "For close_others: the apps to keep open"},
        },
        "required": ["action"],
    },
    "handler": window_control,
}

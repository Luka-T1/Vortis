"""Which HUD panels are on screen. Only voice opens or closes them."""
from __future__ import annotations

import time

from core.hud_state import STATE

PANELS = ("logger", "devices", "models", "tasks", "hands", "plugins")
MAX_OPEN = 3
# Panels that close by themselves after this many seconds without interaction.
AUTO_HIDE = {"plugins": 20.0}
_touched: dict[str, float] = {}
# Spoken names for each panel. English first; "greske", "dogadjaji", "uredjaji", "modeli", "zadaci", "ruke"
# and their diacritic spellings are accepted Serbian spoken aliases.
ALIASES = {
    "log": "logger", "logs": "logger", "logger": "logger", "events": "logger", "errors": "logger",
    "greske": "logger", "greške": "logger", "dogadjaji": "logger", "događaji": "logger",
    "device": "devices", "devices": "devices", "uredjaji": "devices", "uređaji": "devices",
    "model": "models", "models": "models", "modeli": "models",
    "task": "tasks", "tasks": "tasks", "zadaci": "tasks",
    "hand": "hands", "hands": "hands", "ruke": "hands", "hand tracking": "hands",
    "plugin": "plugins", "plugins": "plugins", "add-ons": "plugins", "addons": "plugins",
    "extensions": "plugins",
}


def resolve(name: str) -> str | None:
    key = " ".join(str(name or "").lower().split())
    return key if key in PANELS else ALIASES.get(key)


def open_views() -> list:
    return list(STATE.get("views") or [])


def show(name: str) -> str:
    view = resolve(name)
    if not view:
        return f"There is no {name or 'such'} panel. Panels: {', '.join(PANELS)}."
    views = [v for v in open_views() if v != view] + [view]
    STATE.update(views=views[-MAX_OPEN:])
    touch(view)
    return f"{view.capitalize()} is on the screen."


def touch(view: str) -> None:
    """The user interacted with a panel: its auto-hide clock starts again."""
    view = resolve(view) or ""
    if view in AUTO_HIDE:
        _touched[view] = time.monotonic()


def expire(now: float | None = None) -> list:
    """Close the auto-hiding panels left alone for too long; the ones closed."""
    now = time.monotonic() if now is None else now
    gone = [v for v in open_views()
            if v in AUTO_HIDE and now - _touched.setdefault(v, now) >= AUTO_HIDE[v]]
    if gone:
        STATE.update(views=[v for v in open_views() if v not in gone])
        for v in gone:
            _touched.pop(v, None)
    return gone


def plugin_rows(records: list | None) -> list:
    """The plugins panel's rows: [name, short description, state] where state
    is ON, OFF or ERROR. Files that repeat a built-in tool are left out."""
    rows = []
    for r in records or []:
        if r.get("builtin"):
            continue
        desc = " ".join(str(r.get("description") or r.get("error") or "").split())
        short = desc.split(". ")[0][:90]
        state = "ERROR" if not r.get("valid") else ("ON" if r.get("enabled") else "OFF")
        rows.append([str(r.get("name") or r.get("file") or "?"), short, state])
    return sorted(rows, key=lambda x: (x[2] == "ERROR", x[0].lower()))


def close(name: str = "") -> str:
    if name and str(name).lower() not in ("all", "everything", "sve"):
        view = resolve(name)
        if not view or view not in open_views():
            return f"{name} is not open."
        STATE.update(views=[v for v in open_views() if v != view])
        return f"{view.capitalize()} closed."
    closed = bool(open_views())
    STATE.update(views=[])
    if STATE.get("doc"):
        STATE.update(doc=None)
        closed = True
    holo = STATE.get("holo") or {}
    if holo.get("open"):
        STATE.update(holo=dict(holo, open=False, auto=False))
        closed = True
    if not closed and STATE.get("holo_desk"):
        holo_desk(False)
        return "Holo desk closed."
    return "Closed." if closed else "Nothing was open."


def holo_desk(on: bool) -> str:
    STATE.update(holo_desk=bool(on), camera_backdrop=bool(on))
    return "Holo desk on." if on else "Holo desk off."

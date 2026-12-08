"""Which HUD panels are on screen. Only voice opens or closes them."""
from __future__ import annotations

from core.hud_state import STATE

PANELS = ("logger", "devices", "models", "tasks", "hands")
MAX_OPEN = 3
# Spoken names for each panel. English first; "greske", "dogadjaji", "uredjaji", "modeli", "zadaci", "ruke"
# and their diacritic spellings are accepted Serbian spoken aliases.
ALIASES = {
    "log": "logger", "logs": "logger", "logger": "logger", "events": "logger", "errors": "logger",
    "greske": "logger", "greške": "logger", "dogadjaji": "logger", "događaji": "logger",
    "device": "devices", "devices": "devices", "uredjaji": "devices", "uređaji": "devices",
    "model": "models", "models": "models", "modeli": "models",
    "task": "tasks", "tasks": "tasks", "zadaci": "tasks",
    "hand": "hands", "hands": "hands", "ruke": "hands", "hand tracking": "hands",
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
    return f"{view.capitalize()} is on the screen."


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

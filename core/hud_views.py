"""Which HUD panels are on screen, and closing whatever is on it by voice."""
from __future__ import annotations

import re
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
    from core import clay

    if clay.is_open() and clay.desk().hide():
        closed = True
    if not closed and STATE.get("holo_desk"):
        holo_desk(False)
        return "Holo desk closed."
    return "Closed." if closed else "Nothing was open."


def holo_desk(on: bool) -> str:
    STATE.update(holo_desk=bool(on), camera_backdrop=bool(on))
    return "Holo desk on." if on else "Holo desk off."


# ── "close the window": whatever the user sees on the Vortis screen ─────────

_closed_at = 0.0

_WORDS_ALL = {"all", "everything", "sve", "all windows", "all panels"}
# Names of the things that are not panels, as the user or the model says them.
_KINDS = {
    "doc": ("doc", "document", "brief", "report", "result", "page", "text", "summary", "image", "picture", "chart",
            "graph", "plot", "news", "dokument", "brifing", "izveštaj", "izvestaj", "slika", "grafik", "vesti"),
    "holo": ("holo", "part", "3d", "hologram", "inventor", "deo"),
    "clay": ("clay", "desk", "model", "modelling", "modeling", "display", "3d", "sto"),
    "card": ("card", "kartica"),
    "overlay": ("video", "quiz", "camera", "clip", "kviz", "kamera", "snimak", "key", "settings", "memory", "remote"),
}

_CYR = str.maketrans({
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "ђ": "đ", "е": "e", "ж": "ž", "з": "z", "и": "i", "ј": "j",
    "к": "k", "л": "l", "љ": "lj", "м": "m", "н": "n", "њ": "nj", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t",
    "ћ": "ć", "у": "u", "ф": "f", "х": "h", "ц": "c", "ч": "č", "џ": "dž", "ш": "š"})

_FILL = (r"(?:(?:hey|ok|okay|now|please|just|and|so|then|sir|can you|could you|would you|for me|again|"
         r"vortis|vortex|jarvis|jarvise|džarvis|molim te|molim|sada|sad|odmah|ajde|hajde|e|pa|možeš li da|mozes li da)"
         r"[\s,.!?]+)*")
_THING = (r"(?:window|screen|tab|panel|card|page|document|display|pop ?up|report|picture|image|photo|chart|graph|"
          r"video|quiz|text|list|result|(?:morning )?brief(?:ing)?|news)s?")
_STVAR = (r"(?:prozor|ekran|tab|karticu|panel|stranicu|dokument|prikaz|izveštaj|izvestaj|sliku|grafik|video|kviz|"
          r"tekst|listu|rezultat|(?:jutarnji )?(?:brifing|pregled)|vesti)")
_ALL_EN = (r"everything(?: (?:on (?:the|my) screen|you (?:just )?(?:showed|opened).*))?|"
           r"(?:all|all of)(?: (?:the|these|those|of|them|it|open))*(?: (?:window|screen|tab|panel|card)s?)?")
_ALL_SR = r"sve(?: (?:prozore|ekrane|tabove|kartice|panele|to))?(?: (?:sa|na) (?:ekrana|ekranu))?"
_ONE_EN = (rf"(?:it|this|that|(?:(?:the|this|that|my|your) )?(?:(?:current|last|open|top|other) )?{_THING})"
           r"(?: (?:you|that you|which you) (?:have |'ve )?(?:just )?(?:showed|shown|opened|put|gave|brought).*)?|"
           r"(?:what|whatever|the thing|the one|that thing)(?: that| which)? (?:you|you've|you have) (?:have )?(?:just )?"
           r"(?:showed|shown|show|opened|open|put|displayed|gave|brought|pulled).*")
_ONE_SR = (rf"(?:to|ovo|ga|je|(?:(?:taj|ovaj|tu|ovu|poslednji|zadnji) )?{_STVAR})(?: (?:što|sto|koji|koju|koje) (?:si|mi).*)?|"
           r"(?:ono |to |ovo )?(?:što|sto|šta|sta) (?:si|mi) .*(?:pokaza|prikaza|otvori|izbaci|stavi).*")
_VERB_EN = r"(?:close|hide|dismiss|remove|clear|get rid of|take (?:down|away))(?: down| up)?"
_VERB_SR = r"(?:zatvori|zatvorite|skloni|makni|ukloni|sakrij)(?: mi)?"
_END = r"(?:[\s,.!?]+(?:please|now|sir|for me|again|down|off|from (?:the|my) screen|from here|vortis|jarvis|jarvise|molim te|molim|sada|sad|odmah|sa ekrana))*[\s,.!?]*$"
_CLOSE_ALL = re.compile(rf"^{_FILL}(?:{_VERB_EN} (?:{_ALL_EN})|{_VERB_SR} {_ALL_SR}){_END}", re.IGNORECASE)
_CLOSE_ONE = re.compile(rf"^{_FILL}(?:{_VERB_EN} (?:{_ONE_EN})|{_VERB_SR} (?:{_ONE_SR})){_END}", re.IGNORECASE)
# "close the window in Chrome" is about another program, not this screen.
_ELSEWHERE = re.compile(r"\b(?:in|on|u|na) (?!(?:the |my |your )?(?:screen|display|hud|front|ekran|vortis|jarvis))"
                        r"(?:the |my )?\w+", re.IGNORECASE)


def wants_close(text: str) -> str:
    """'one' or 'all' when the whole sentence asks to close what is on the
    Vortis screen, '' otherwise (another program named, or something else)."""
    t = " ".join(str(text or "").lower().replace("’", "'").translate(_CYR).split())
    if not t or len(t.split()) > 16:
        return ""
    if _CLOSE_ALL.match(t):
        kind = "all"
    elif _CLOSE_ONE.match(t):
        kind = "one"
    else:
        return ""
    return "" if _ELSEWHERE.search(t) else kind


def closed_since(moment: float) -> bool:
    """Whether something was closed by voice at or after `moment` (time.monotonic).
    The same reading counts: on Windows the clock moves in steps of about 16 ms."""
    return _closed_at > 0 and _closed_at >= moment


def note_closed() -> None:
    global _closed_at
    _closed_at = time.monotonic()


def _overlays(player, everything: bool, small: bool) -> list:
    """Things drawn over the page by the window itself: video, quiz, camera, dialogs."""
    fn = getattr(player, "close_overlay", None) if player is not None else None
    if not callable(fn):
        return []
    try:
        found = fn(everything, small)
    except Exception as e:
        print(f"[HUD] closing an overlay: {e}")
        return []
    return list(found) if isinstance(found, (list, tuple)) else []


def _close_surface(key: str) -> str:
    if key == "doc":
        title = str((STATE.get("doc") or {}).get("title") or "").strip()
        STATE.update(doc=None)
        return title or "The document"
    if key == "card":
        title = str((STATE.get("card") or {}).get("title") or "").strip()
        STATE.update(card=None)
        return title or "The card"
    if key == "holo":
        STATE.update(holo=dict(STATE.get("holo") or {}, open=False, auto=False))
        return "The 3D part"
    if key == "clay":
        from core import clay

        clay.desk().hide()
        STATE.update(clay=dict(STATE.get("clay") or {}, open=False))
        return "The modelling desk"
    views = open_views()
    STATE.update(views=views[:-1])
    return views[-1].capitalize() if views else ""


def close_front(player=None) -> str:
    """Close the one thing on top; '' when the screen is already clear."""
    gone = _overlays(player, False, False)
    if not gone:
        up = STATE.newest_first()
        if "doc" in up and "card" in up:
            up.remove("card")                 # a card is not drawn while a document is open
        gone = [_close_surface(up[0])] if up else _overlays(player, False, True)
    if not gone:
        return ""
    note_closed()
    return f"{gone[0]} closed."


def close_all(player=None) -> str:
    gone = _overlays(player, True, False) + _overlays(player, True, True)
    while True:
        up = STATE.newest_first()
        if not up:
            break
        gone.append(_close_surface(up[0]))
    if not gone:
        return ""
    note_closed()
    return "Closed: " + ", ".join(gone) + "."


def close_said(name: str = "", player=None) -> str:
    """Close by the name the user gave: a panel, a document by its title, 'all', or the one on top."""
    said = " ".join(str(name or "").lower().split())
    if said in _WORDS_ALL:
        return close_all(player) or close()
    view = resolve(said)
    if view and view in open_views():
        out = close(view)
        note_closed()
        return out
    words = set(re.findall(r"[^\W_]+", said))
    title = str((STATE.get("doc") or {}).get("title") or "").lower()
    up = STATE.newest_first()
    if "doc" in up and words and (words & set(_KINDS["doc"]) or said in title or title in said):
        out = _close_surface("doc")
    elif "clay" in up and words & set(_KINDS["clay"]):
        out = _close_surface("clay")
    elif "holo" in up and words & set(_KINDS["holo"]):
        out = _close_surface("holo")
    elif "card" in up and words & set(_KINDS["card"]):
        out = _close_surface("card")
    elif view or (words & {w for kind in ("doc", "holo", "clay", "card") for w in _KINDS[kind]}):
        return f"{name} is not open."
    elif words & set(_KINDS["overlay"]):
        gone = _overlays(player, False, False) or _overlays(player, False, True)
        if not gone:
            return f"{name} is not open."
        out = gone[0]
    else:
        return close_front(player) or "Nothing is open on the Vortis screen."
    note_closed()
    return f"{out} closed."


# Tools the model reaches for when it hears "close the window". They act on
# Windows programs, so the sentence is checked before they run.
_CLOSERS = {"computer_settings", "computer_control", "window_control", "browser_control", "video_player",
            "shutdown_jarvis", "hud_panels", "close_camera"}
_CLOSING = re.compile(r"clos|hide|stop|quit|minimi|escape|esc\b|show_desktop|sleep_display|dismiss", re.IGNORECASE)


def instead_of(tool: str, args: dict, said: str, said_at: float, player=None) -> str:
    """The user said 'close the window' and the model picked a tool: close what
    is on the Vortis screen instead. '' lets the tool run as it was called."""
    kind = wants_close(said) if tool in _CLOSERS else ""
    if not kind:
        return ""
    if tool not in ("shutdown_jarvis", "close_camera"):
        asked = " ".join(str(args.get(k) or "") for k in ("action", "description", "value", "key", "keys"))
        if not _CLOSING.search(asked) and "ctrl+w" not in asked.lower() and "alt+f4" not in asked.lower():
            return ""
    if closed_since(said_at):
        return "Already closed. Say one or two words at most."
    if tool == "hud_panels":
        return ""
    out = close_all(player) if kind == "all" else close_front(player)
    return f"{out} Say one or two words at most." if out else ""

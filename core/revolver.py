from __future__ import annotations

import itertools
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

KINDS = ("key", "inventor", "view", "holo", "say", "hud", "app", "url")
BLOCKED_KEYS = {"alt+f4", "ctrl+w", "ctrl+q", "ctrl+shift+w", "ctrl+f4", "ctrl+n", "ctrl+shift+n", "win+d"}
BLOCKED_ACTIONS = {"new_part", "launch", "launch_app", "open", "close", "quit", "exit", "shutdown"}
MATERIAL_ORDER = ("al7075", "ti64", "cfrp", "steel4340")
SNAP_STEPS = (0.5, 1.0, 5.0, 10.0)
IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".bmp")
from core.user_dirs import folder as _user_folder

REF_DIR = _user_folder("documents") / "Vortis" / "Inventor" / "refs"
MAX_CHAMBERS = 6
MAX_ROUNDS = 6


@dataclass(frozen=True)
class Round:
    id: str
    label: str
    kind: str
    arg: object = None


@dataclass(frozen=True)
class Chamber:
    id: str
    label: str
    rounds: tuple


def _keys(chamber: str, label: str, rows) -> Chamber:
    return Chamber(chamber, label, tuple(Round(n.lower().replace(" ", "_"), n, "key", combo) for n, combo in rows))


def _inv(rid, label, action, **params) -> Round:
    return Round(rid, label, "inventor", (action, params))


INVENTOR = (
    Chamber("view", "VIEW", (
        Round("iso", "ISO", "view", "iso"), Round("top", "TOP", "view", "top"),
        Round("front", "FRONT", "view", "front"), Round("right", "RIGHT", "view", "right"),
        Round("fit", "FIT", "view", "fit"), Round("section", "SECTION", "holo", {"tool": "section"}))),
    Chamber("plan", "PLAN", (
        Round("draw", "DRAW", "holo", {"tool": "plan", "plan": "draw"}),
        Round("hole", "HOLE", "holo", {"tool": "plan", "plan": "hole"}),
        Round("pocket", "POCKET", "holo", {"tool": "plan", "plan": "pocket"}),
        Round("slot", "SLOT", "holo", {"tool": "plan", "plan": "slot"}),
        Round("boss", "BOSS", "holo", {"tool": "plan", "plan": "boss"}),
        _inv("lighten", "LIGHTEN", "lighten"))),
    Chamber("shape", "SHAPE", (
        Round("pull", "PULL", "holo", {"tool": "pull"}),
        _inv("fillet", "FILLET", "fillet", edges="vertical"),
        _inv("chamfer", "CHAMFER", "chamfer", edges="top"),
        _inv("shell", "SHELL", "shell", open="top"),
        _inv("mirror", "MIRROR", "mirror", plane="yz"),
        _inv("pattern", "PATTERN", "pattern", kind="circular", count=4))),
    Chamber("measure", "MEASURE", (
        Round("dims", "DIMS", "holo", {"tool": "dims"}),
        Round("measure", "MEASURE", "holo", {"tool": "measure"}),
        _inv("mass", "MASS", "mass"),
        Round("material", "MATERIAL", "inventor", ("material", {})),
        _inv("params", "PARAMS", "parameters"),
        _inv("check", "CHECK", "suggest"))),
    Chamber("ref", "REF", (
        Round("image", "IMAGE", "inventor", ("image", {})),
        Round("model", "MODEL", "inventor", ("from_image", {})),
        Round("photo", "PHOTO", "inventor", ("photo", {})),
        Round("trace", "TRACE", "say", "trace"),
        Round("snap", "SNAP", "holo", {"tool": "snap"}))),
    Chamber("out", "OUT", (
        _inv("undo", "UNDO", "undo"), _inv("redo", "REDO", "redo"), _inv("save", "SAVE", "save"),
        _inv("step", "STEP", "export", format="step"), _inv("stl", "STL", "export", format="stl"),
        _inv("status", "STATUS", "status"))),
)

def _app(rid, label, name, combo=None) -> Round:
    return Round(rid, label, "app", (name, combo))


HOME = (
    Chamber("vortis", "VORTIS", tuple(Round(n.lower(), n, "hud", n)
                                      for n in ("CAMERA", "HOLO", "VIEW", "MEMORY", "PHONE", "TV"))),  # fallback
    Chamber("inventor", "INVENTOR", (
        Round("open", "OPEN", "hud", "INVENTOR"),
        Round("image", "IMAGE", "inventor", ("image", {})),
        Round("model", "MODEL", "inventor", ("from_image", {})),
        Round("photo", "PHOTO", "inventor", ("photo", {})),
        Round("trace", "TRACE", "say", "trace"))),
    Chamber("excel", "EXCEL", (
        _app("open", "OPEN", "excel"), _app("save", "SAVE", "excel", "ctrl+s"),
        _app("undo", "UNDO", "excel", "ctrl+z"), _app("find", "FIND", "excel", "ctrl+f"))),
    Chamber("browser", "BROWSER", (
        Round("open", "OPEN", "url", "https://www.google.com"),
        _app("new_tab", "NEW TAB", "", "ctrl+t"), _app("back", "BACK", "", "alt+left"),
        _app("reload", "RELOAD", "", "f5"))),
    Chamber("files", "FILES", (
        _app("open", "OPEN", "explorer"), _app("up", "UP", "explorer", "alt+up"),
        _app("back", "BACK", "explorer", "alt+left"), _app("search", "SEARCH", "explorer", "ctrl+e"))),
    Chamber("mail", "MAIL", (
        Round("gmail", "GMAIL", "url", "https://mail.google.com"),
        _app("search", "SEARCH", "", "/"))),
)

APP_WAIT = 2.5

REVOLVERS = {
    "home": ("VORTIS", HOME),
    "inventor": ("INVENTOR", INVENTOR),
    "browser": ("BROWSER", (
        _keys("tabs", "TABS", [("NEW TAB", "ctrl+t"), ("NEXT TAB", "ctrl+tab"), ("PREV TAB", "ctrl+shift+tab"),
                               ("REOPEN TAB", "ctrl+shift+t")]),
        _keys("page", "PAGE", [("BACK", "alt+left"), ("FORWARD", "alt+right"), ("FIND", "ctrl+f"),
                               ("ADDRESS", "ctrl+l"), ("RELOAD", "f5")]))),
    "explorer": ("FILES", (
        _keys("go", "GO", [("UP", "alt+up"), ("BACK", "alt+left"), ("FORWARD", "alt+right"), ("ADDRESS", "ctrl+l")]),
        _keys("view", "VIEW", [("SEARCH", "ctrl+e"), ("REFRESH", "f5"), ("PROPERTIES", "alt+enter")]))),
    "code": ("EDITOR", (
        _keys("nav", "NAV", [("COMMANDS", "ctrl+shift+p"), ("OPEN FILE", "ctrl+p"), ("SEARCH", "ctrl+shift+f"),
                             ("GO TO LINE", "ctrl+g")]),
        _keys("edit", "EDIT", [("SAVE", "ctrl+s"), ("COMMENT", "ctrl+/"), ("UNDO", "ctrl+z"), ("REDO", "ctrl+y"),
                               ("TERMINAL", "ctrl+`")]))),
    "office": ("OFFICE", (
        _keys("edit", "EDIT", [("UNDO", "ctrl+z"), ("REDO", "ctrl+y"), ("FIND", "ctrl+f"), ("SAVE", "ctrl+s")]),
        _keys("format", "FORMAT", [("BOLD", "ctrl+b"), ("ITALIC", "ctrl+i"), ("UNDERLINE", "ctrl+u")]))),
    "mail": ("MAIL", (
        _keys("mail", "MAIL", [("SEARCH", "ctrl+e"), ("REPLY", "ctrl+r"), ("FORWARD", "ctrl+f")]),)),
    "media": ("MEDIA", (
        _keys("play", "PLAY", [("PLAY", "media_play"), ("NEXT", "media_next"), ("PREVIOUS", "media_prev")]),
        _keys("sound", "SOUND", [("MUTE", "media_mute"), ("VOLUME UP", "volume_up"),
                                 ("VOLUME DOWN", "volume_down")]))),
    "notepad": ("NOTEPAD", (
        _keys("edit", "EDIT", [("SAVE", "ctrl+s"), ("FIND", "ctrl+f"), ("REPLACE", "ctrl+h"), ("UNDO", "ctrl+z"),
                               ("SELECT ALL", "ctrl+a")]),)),
    "default": ("APP", (
        _keys("edit", "EDIT", [("COPY", "ctrl+c"), ("PASTE", "ctrl+v"), ("UNDO", "ctrl+z"), ("SAVE", "ctrl+s")]),)),
}

HOOKS: dict = {"say": None, "state": None}
_seq = itertools.count(1)
_material = [-1]
_snap = [0]


def check() -> list[str]:
    problems = []
    for kind, (_, chambers) in REVOLVERS.items():
        if not 1 <= len(chambers) <= MAX_CHAMBERS:
            problems.append(f"{kind}: {len(chambers)} chambers")
        ids = set()
        for c in chambers:
            if not 1 <= len(c.rounds) <= MAX_ROUNDS:
                problems.append(f"{kind}.{c.id}: {len(c.rounds)} rounds")
            for r in c.rounds:
                rid = f"{c.id}.{r.id}"
                if rid in ids:
                    problems.append(f"{kind}.{rid}: duplicate")
                ids.add(rid)
                if r.kind not in KINDS:
                    problems.append(f"{kind}.{rid}: kind {r.kind}")
                if r.kind == "key" and str(r.arg).lower() in BLOCKED_KEYS:
                    problems.append(f"{kind}.{rid}: {r.arg} opens or closes")
                if r.kind == "inventor" and r.arg[0] in BLOCKED_ACTIONS:
                    problems.append(f"{kind}.{rid}: {r.arg[0]} opens or closes")
    return problems


def current_kind() -> str:
    try:
        from core.gesture_modes import router

        mode = router().mode
        if mode == "inventor":
            return "inventor"
        if mode == "hud":
            return "home"
    except Exception:
        pass
    from core import appmenu

    kind = appmenu.current()
    return kind if kind in REVOLVERS else "default"


def _chambers(kind: str) -> tuple:
    """The chambers of a revolver; the home one follows the user's main menu."""
    chambers = REVOLVERS.get(kind, REVOLVERS["default"])[1]
    if kind != "home":
        return chambers
    try:
        from core import home_menu

        rounds = tuple(Round(i["label"].lower().replace(" ", "_"), i["label"], "hud", i["label"])
                       for i in home_menu.items() if i["target"] != "inventor")[:MAX_ROUNDS]
    except Exception:
        return chambers
    return tuple(Chamber(c.id, c.label, rounds) if c.id == "vortis" and rounds else c for c in chambers)


def payload(kind: str) -> dict:
    title, chambers = REVOLVERS.get(kind, REVOLVERS["default"])[0], _chambers(kind)
    return {"app": kind, "title": title,
            "chambers": [{"id": c.id, "label": c.label,
                          "rounds": [{"id": f"{c.id}.{r.id}", "label": r.label} for r in c.rounds]}
                         for c in chambers]}


def labels(kind: str) -> list[str]:
    return [r["id"] for c in payload(kind)["chambers"] for r in c["rounds"]]


def find(kind: str, item: str) -> Optional[Round]:
    chamber, _, rid = str(item or "").partition(".")
    for c in _chambers(kind):
        if c.id == chamber:
            for r in c.rounds:
                if r.id == rid:
                    return r
    return None


def _state():
    if HOOKS["state"] is not None:
        return HOOKS["state"]
    from core.hud_state import STATE

    return STATE


def holo(tool: dict) -> str:
    st = _state()
    tool = dict(tool)
    if tool.get("tool") == "snap":
        _snap[0] = (_snap[0] + 1) % len(SNAP_STEPS)
        tool["step"] = SNAP_STEPS[_snap[0]]
    st.update(holo_tool=dict(tool, n=next(_seq)))
    held = st.get("holo") or {}
    if not held.get("open"):
        st.update(holo=dict(held, open=True, auto=True))
    name = tool.get("plan") or tool["tool"]
    return f"{name.upper()} ON THE HOLOGRAM" + (f" · {tool['step']:g} MM" if "step" in tool else "")


def newest_image(dirs=None) -> Optional[Path]:
    home = Path.home()
    dirs = dirs or (REF_DIR, _user_folder("pictures"), _user_folder("downloads"), _user_folder("desktop"))
    best = None
    for d in dirs:
        try:
            for f in Path(d).iterdir():
                if f.suffix.lower() in IMAGE_TYPES and f.is_file():
                    if best is None or f.stat().st_mtime > best.stat().st_mtime:
                        best = f
        except OSError:
            continue
    return best


def _part_width(svc) -> Optional[float]:
    size = (svc.last or {}).get("size_mm")
    return size[0] if size else None


def _inventor(action: str, params: dict) -> str:
    from core.inventor.service import service

    svc = service()
    params = dict(params)
    if action == "material":
        _material[0] = (_material[0] + 1) % len(MATERIAL_ORDER)
        params["material"] = MATERIAL_ORDER[_material[0]]
    if action == "photo":
        from core import webcam

        path = webcam.snapshot(REF_DIR / f"sketch-{time.strftime('%Y%m%d-%H%M%S')}.png")
        action, params = "image", {"path": str(path)}
    if action == "image":
        if not params.get("path"):
            found = newest_image()
            if found is None:
                return "No picture found in Pictures, Downloads or Desktop."
            params["path"] = str(found)
        params.setdefault("on", "top")
        width = _part_width(svc)
        if width:
            params.setdefault("width", width)
    return svc.run(action, params)


def _trace() -> str:
    image = newest_image()
    if image is None:
        return "No reference picture to read."
    say: Optional[Callable[[str], None]] = HOOKS["say"]
    if say is None:
        return "Voice is not ready."
    say(f"Look at the reference picture {image} of the part I am modelling in Inventor. Read or estimate its "
        f"main dimensions in millimetres, propose standard sizes, and list the Inventor steps to model it. "
        f"Wait for my yes before you change the part.")
    return "READING THE PICTURE"


def _app_round(r: Round) -> str:
    from core import appmenu

    name, combo = r.arg
    if name and (combo is None or appmenu.current() == "default"):
        from actions.open_app import _launch_windows

        if not _launch_windows(name):
            return f"COULD NOT OPEN {name.upper()}"
        if combo is None:
            return f"OPENING {name.upper()}"
        time.sleep(APP_WAIT)
    if combo:
        return r.label if appmenu.send(str(combo)) else f"{r.label} WORKS ONLY ON WINDOWS"
    return r.label


def hud_item(kind: str, item: str) -> Optional[str]:
    r = find(kind, item)
    return str(r.arg) if r is not None and r.kind == "hud" else None


def fire(kind: str, item: str) -> Optional[str]:
    r = find(kind, item)
    if r is None:
        return None
    try:
        from core import habits

        habits.record(f"menu {r.label}" if r.kind != "app" else f"menu {r.arg[0] or 'app'} {r.label}")
    except Exception:
        pass
    if r.kind == "key":
        from core import appmenu

        return r.label if appmenu.send(str(r.arg)) else f"{r.label} WORKS ONLY ON WINDOWS"
    if r.kind == "holo":
        return holo(r.arg)
    if r.kind == "view":
        from core.inventor.service import service

        holo({"tool": "view", "view": r.arg})
        service().view_command(str(r.arg))
        return f"VIEW {r.label}"
    if r.kind == "say":
        return _trace()
    if r.kind == "url":
        import webbrowser

        webbrowser.open(str(r.arg))
        return r.label
    if r.kind == "app":
        return _app_round(r)
    action, params = r.arg
    return _inventor(action, params)


def source() -> tuple[str, list]:
    kind = current_kind()
    p = payload(kind)
    st = _state()
    if (st.get("revolver") or {}).get("app") != kind:
        st.update(revolver=p)
    return p["title"], labels(kind)


def _fire_and_tell(kind: str, item: str) -> None:
    try:
        text = fire(kind, item)
    except Exception as e:
        text = f"{item}: {e}"
    if text:
        _state().toast(str(text).upper()[:60])


def handle(item: str) -> bool:
    kind = current_kind()
    r = find(kind, item)
    if r is None or r.kind == "hud":
        return False
    import threading

    threading.Thread(target=_fire_and_tell, args=(kind, item), daemon=True).start()
    return True


def install(radial, say: Optional[Callable[[str], None]] = None) -> None:
    HOOKS["say"] = say
    radial.source = source
    radial.handler = handle

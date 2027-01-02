"""The radial main menu of the HUD, rearranged by voice.

Every entry is {"label", "kind", "target"}. Kinds:
  builtin  a HUD feature handled in gui/web_hud.py (BUILTINS)
  panel    a HUD panel from core.hud_views.PANELS
  app      an allowed app from core.operate.apps
  url      a web address, opened in the browser
  ask      a sentence sent to the assistant as if the user had typed it
Named templates are presets the menu can morph into.
"""
from __future__ import annotations

import json
import threading
from pathlib import Path

from core.files import atomic_write

PATH = Path.home() / ".vortis" / "home_menu.json"
KINDS = ("builtin", "panel", "app", "url", "ask")
BUILTINS = ("holo", "tv", "phone", "camera", "view", "memory", "inventor", "clay")
MAX = 8
MAX_ASK = 200
DEFAULT_TEMPLATE = "essentials"


def label_of(text: str) -> str:
    return " ".join(str(text or "").upper().split())[:12]


def _b(name: str) -> dict:
    return {"label": name.upper(), "kind": "builtin", "target": name}


def _p(name: str) -> dict:
    return {"label": name.upper(), "kind": "panel", "target": name}


def _a(label: str, app: str) -> dict:
    return {"label": label, "kind": "app", "target": app}


def _ask(label: str, sentence: str) -> dict:
    return {"label": label, "kind": "ask", "target": sentence}


_WEATHER = _ask("WEATHER", "What's the weather today?")
_AGENDA = _ask("AGENDA", "What is on my calendar today?")
_MUSIC = _ask("MUSIC", "Play some music.")
_NOTES = _a("NOTES", "notepad")
_FOCUS = _ask("FOCUS", "Start a 25 minute focus timer.")
_MAIL = _ask("MAIL", "Check my inbox and tell me what is new.")
_BROWSER = {"label": "BROWSER", "kind": "url", "target": "https://www.google.com"}
_SEARCH = _ask("SEARCH", "I want to search the web. Ask me what for.")

TEMPLATES: dict[str, dict] = {
    "essentials": {
        "about": "Camera, holo, view, memory, weather, agenda, music and notes.",
        "items": [_b("camera"), _b("holo"), _b("view"), _b("memory"), _WEATHER, _AGENDA, _MUSIC, _NOTES]},
    "work": {
        "about": "Mail, agenda, focus timer, notes, files, browser, tasks and view.",
        "items": [_MAIL, _AGENDA, _FOCUS, _NOTES, _a("FILES", "explorer"), _BROWSER, _p("tasks"), _b("view")]},
    "study": {
        "about": "Focus timer, study cards, quiz, notes, search, view, camera and memory.",
        "items": [_FOCUS, _ask("CARDS", "Quiz me with my study cards."),
                  _ask("QUIZ", "Summarize the page or video I copied and quiz me on it."),
                  _NOTES, _SEARCH, _b("view"), _b("camera"), _b("memory")]},
    "media": {
        "about": "Music, TV, phone, camera, volume, view and holo.",
        "items": [_MUSIC, _b("tv"), _b("phone"), _b("camera"), _ask("VOLUME UP", "Turn the volume up."),
                  _ask("VOLUME DOWN", "Turn the volume down."), _b("view"), _b("holo")]},
    "maker": {
        "about": "Inventor, holo, camera, view, TV, devices, models and plugins.",
        "items": [_b("inventor"), _b("holo"), _b("camera"), _b("view"), _b("tv"),
                  _p("devices"), _p("models"), _p("plugins")]},
}


def catalog() -> dict[str, dict]:
    """Every entry the menu can be asked for by label: all templates, builtins and panels."""
    from core.hud_views import PANELS

    out: dict[str, dict] = {}
    for t in TEMPLATES.values():
        for i in t["items"]:
            out.setdefault(i["label"], dict(i))
    for name in BUILTINS:
        out.setdefault(name.upper(), _b(name))
    for name in PANELS:
        out.setdefault(name.upper(), _p(name))
    return out


def clean(item) -> dict | None:
    """The normalised entry, or None when it is not valid."""
    if not isinstance(item, dict):
        return None
    out = {"label": label_of(item.get("label")), "kind": str(item.get("kind") or "").lower(),
           "target": str(item.get("target") or "").strip()}
    kind, target = out["kind"], out["target"]
    if not out["label"] or kind not in KINDS or not target:
        return None
    if kind == "builtin":
        out["target"] = target.lower()
        return out if out["target"] in BUILTINS else None
    if kind == "panel":
        from core.hud_views import PANELS

        out["target"] = target.lower()
        return out if out["target"] in PANELS else None
    if kind == "app":
        from core.operate.apps import ALLOWED, normalize

        out["target"] = normalize(target)
        return out if out["target"] in ALLOWED else None
    if kind == "url":
        low = target.lower()
        return out if low.startswith(("https://", "http://")) and len(target.split()) == 1 else None
    return out if len(target) <= MAX_ASK else None


def _defaults() -> list:
    return [dict(i) for i in TEMPLATES[DEFAULT_TEMPLATE]["items"]]


class HomeMenu:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else PATH
        self._lock = threading.Lock()
        self._items: list | None = None
        self._listeners: list = []

    # reading
    def _ready(self) -> list:
        if self._items is None:
            self._items = self._load()
        return self._items

    def _load(self) -> list:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _defaults()
        seen, out = set(), []
        for i in (raw if isinstance(raw, list) else []):
            c = clean(i)
            if c and c["label"] not in seen:
                seen.add(c["label"])
                out.append(c)
        return out[:MAX] or _defaults()

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            atomic_write(self.path, json.dumps(self._items, indent=1))
        except OSError as e:
            print(f"[Menu] could not save {self.path}: {e}")

    def items(self) -> list:
        with self._lock:
            return [dict(i) for i in self._ready()]

    def labels(self) -> list:
        return [i["label"] for i in self.items()]

    def find(self, label: str) -> dict | None:
        want = label_of(label)
        return next((i for i in self.items() if i["label"] == want), None)

    def templates(self) -> dict:
        return {name: t["about"] for name, t in TEMPLATES.items()}

    # change notification
    def on_change(self, fn) -> None:
        self._listeners.append(fn)

    def _changed(self) -> None:
        for fn in list(self._listeners):
            try:
                fn()
            except Exception as e:
                print(f"[Menu] listener: {e}")

    def _commit(self, items: list) -> None:
        self._items = items
        self._save()

    # editing
    def add(self, label: str, kind: str, target: str, position: int | None = None) -> str:
        kind = str(kind or "").lower()
        target = str(target or "").strip()
        if kind == "url" and target and "://" not in target:
            target = "https://" + target
        item = clean({"label": label, "kind": kind, "target": target})
        if item is None:
            return self._why(label, kind, target)
        with self._lock:
            cur = [i for i in self._ready() if i["label"] != item["label"]]
            if len(cur) >= MAX:
                return f"The main menu is full ({MAX}). Take one off first."
            at = len(cur) if position is None else max(0, min(int(position) - 1, len(cur)))
            cur.insert(at, item)
            self._commit(cur)
        self._changed()
        return f"{item['label']} is on the main menu."

    @staticmethod
    def _why(label, kind, target) -> str:
        if not label_of(label):
            return "The menu entry needs a name."
        if kind not in KINDS:
            return f"An entry is one of: {', '.join(KINDS)}."
        if kind == "app":
            from core.operate.apps import ALLOWED

            return f"{target or 'That app'} is not on the allowed list: {', '.join(sorted(ALLOWED))}."
        if kind == "url":
            return "That is not a web address (http or https)."
        if kind == "builtin":
            return f"{target or 'That'} is not a built-in. Built-ins: {', '.join(BUILTINS)}."
        if kind == "panel":
            from core.hud_views import PANELS

            return f"{target or 'That'} is not a panel. Panels: {', '.join(PANELS)}."
        return f"An ask entry needs a sentence of at most {MAX_ASK} characters."

    def remove(self, label: str) -> str:
        want = label_of(label)
        with self._lock:
            cur = self._ready()
            kept = [i for i in cur if i["label"] != want]
            if len(kept) == len(cur):
                return f"{want or 'That'} is not on the main menu."
            if not kept:
                return "The main menu needs at least one entry."
            self._commit(kept)
        self._changed()
        return f"{want} is off the main menu."

    def move(self, label: str, position: int) -> str:
        want = label_of(label)
        with self._lock:
            cur = list(self._ready())
            item = next((i for i in cur if i["label"] == want), None)
            if item is None:
                return f"{want or 'That'} is not on the main menu."
            cur.remove(item)
            at = max(0, min(int(position) - 1, len(cur)))
            cur.insert(at, item)
            self._commit(cur)
        self._changed()
        return f"{want} is now number {at + 1} on the main menu."

    def set_items(self, items: list) -> str:
        out, seen = [], set()
        for i in (items if isinstance(items, list) else []):
            c = clean(i)
            if c is None:
                return f"Entry {i!r} is not valid."
            if c["label"] not in seen:
                seen.add(c["label"])
                out.append(c)
        if not out:
            return "The main menu needs at least one entry."
        if len(out) > MAX:
            return f"The main menu holds {MAX} entries at most."
        with self._lock:
            self._commit(out)
        self._changed()
        return "The main menu is now: " + ", ".join(i["label"] for i in out) + "."

    def apply_template(self, name: str) -> str:
        key = str(name or "").strip().lower()
        if key not in TEMPLATES:
            return f"There is no template called {name or 'that'}. Templates: {', '.join(TEMPLATES)}."
        with self._lock:
            self._commit([dict(i) for i in TEMPLATES[key]["items"]])
        self._changed()
        return f"The main menu is now the {key} set: " + ", ".join(self.labels()) + "."

    def reset(self) -> str:
        with self._lock:
            self._commit(_defaults())
        self._changed()
        return "The main menu is back to the essentials."

    # running an entry
    def run(self, label: str, win=None) -> str:
        item = self.find(label)
        if item is None and str(label or "").lower() in BUILTINS:
            item = _b(str(label).lower())
        if item is None:
            return f"{label or 'That'} is not on the main menu."
        kind, target = item["kind"], item["target"]
        if kind == "builtin":
            from core import screen

            return screen.call("builtin", win, target) or item["label"]
        if kind == "panel":
            from core import hud_views

            return hud_views.show(target)
        if kind == "app":
            from core.operate.apps import launch

            return launch({"name": target})
        if kind == "url":
            import webbrowser

            threading.Thread(target=webbrowser.open, args=(target,), daemon=True).start()
            return f"Opening {item['label'].title()}."
        send = getattr(win, "on_text_command", None)
        if not callable(send):
            return "The assistant is not connected."
        threading.Thread(target=send, args=(target,), daemon=True).start()
        return f"Asking: {item['label'].title()}."


_MENU: HomeMenu | None = None


def menu() -> HomeMenu:
    global _MENU
    if _MENU is None:
        _MENU = HomeMenu()
    return _MENU


def items() -> list:
    return menu().items()


def labels() -> list:
    return menu().labels()


def find(label: str):
    return menu().find(label)


def add(label, kind, target, position=None) -> str:
    return menu().add(label, kind, target, position)


def remove(label) -> str:
    return menu().remove(label)


def move(label, position) -> str:
    return menu().move(label, position)


def set_items(items_: list) -> str:
    return menu().set_items(items_)


def apply_template(name) -> str:
    return menu().apply_template(name)


def templates() -> dict:
    return menu().templates()


def reset() -> str:
    return menu().reset()


def run(label, win=None) -> str:
    return menu().run(label, win)


def on_change(fn) -> None:
    menu().on_change(fn)

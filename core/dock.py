"""The row of shortcut circles at the bottom of the holo desk, edited by voice."""
from __future__ import annotations

import json
import threading
from pathlib import Path

from core.files import atomic_write

PATH = Path.home() / ".vortis" / "dock.json"
KINDS = ("panel", "app", "url")
MAX = 14
DEFAULT = [
    {"label": "LOGGER", "kind": "panel", "target": "logger"},
    {"label": "DEVICES", "kind": "panel", "target": "devices"},
    {"label": "MODELS", "kind": "panel", "target": "models"},
    {"label": "TASKS", "kind": "panel", "target": "tasks"},
    {"label": "HANDS", "kind": "panel", "target": "hands"},
    {"label": "INVENTOR", "kind": "app", "target": "inventor"},
    {"label": "FILES", "kind": "app", "target": "explorer"},
]


def label_of(text: str) -> str:
    return " ".join(str(text or "").upper().split())[:12]


class Dock:
    def __init__(self, path: Path = PATH):
        self.path = path
        self._lock = threading.Lock()
        self._items: list | None = None

    def items(self) -> list:
        with self._lock:
            if self._items is None:
                self._items = self._load()
            return [dict(i) for i in self._items]

    def _load(self) -> list:
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return [dict(i) for i in DEFAULT]
        out = [dict(i, label=label_of(i["label"])) for i in (raw if isinstance(raw, list) else [])
               if self.valid(i)]
        return out[:MAX]

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(self.path, json.dumps(self._items, indent=1))

    @staticmethod
    def valid(item) -> bool:
        if not isinstance(item, dict) or not label_of(item.get("label")):
            return False
        kind, target = item.get("kind"), str(item.get("target") or "")
        if kind == "url":
            return target.startswith(("https://", "http://"))
        if kind == "panel":
            from core.hud_views import PANELS

            return target in PANELS
        if kind == "app":
            from core.operate.apps import ALLOWED, normalize

            return normalize(target) in ALLOWED
        return False

    def find(self, label: str) -> dict | None:
        want = label_of(label)
        return next((i for i in self.items() if i["label"] == want), None)

    def add(self, label: str, kind: str, target: str) -> str:
        kind = str(kind or "").lower()
        target = str(target or "").strip()
        if kind == "url" and target and "://" not in target:
            target = "https://" + target
        if kind == "app":
            from core.operate.apps import normalize

            target = normalize(target)
        item = {"label": label_of(label), "kind": kind, "target": target}
        if not self.valid(item):
            if kind == "app":
                from core.operate.apps import ALLOWED

                return f"{target or 'That app'} is not on the allowed list: {', '.join(sorted(ALLOWED))}."
            return "That shortcut needs a name and a panel, an allowed app or a web address."
        with self._lock:
            if self._items is None:
                self._items = self._load()
            self._items = [i for i in self._items if i["label"] != item["label"]]
            if len(self._items) >= MAX:
                return f"The dock is full ({MAX}). Remove one first."
            self._items.append(item)
            self._save()
        return f"{item['label']} is on the dock."

    def remove(self, label: str) -> str:
        want = label_of(label)
        with self._lock:
            if self._items is None:
                self._items = self._load()
            kept = [i for i in self._items if i["label"] != want]
            if len(kept) == len(self._items):
                return f"{want or 'That'} is not on the dock."
            self._items = kept
            self._save()
        return f"{want} is off the dock."

    def reset(self) -> str:
        with self._lock:
            self._items = [dict(i) for i in DEFAULT]
            self._save()
        return "The dock is back to its default shortcuts."


_DOCK: Dock | None = None


def dock() -> Dock:
    global _DOCK
    if _DOCK is None:
        _DOCK = Dock()
    return _DOCK


def open_item(item: dict) -> str:
    from core import hud_views

    if item["kind"] == "panel":
        return hud_views.show(item["target"])
    if item["kind"] == "app":
        from core.operate.apps import launch

        return launch({"name": item["target"]})
    import webbrowser

    threading.Thread(target=webbrowser.open, args=(item["target"],), daemon=True).start()
    return f"Opening {item['label'].title()}."

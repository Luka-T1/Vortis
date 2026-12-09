from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Callable, Optional

MAX_SHOWN = 3
SPEAK_FROM = 80


@dataclass
class Suggestion:
    id: str
    title: str
    why: str
    priority: int
    steps: list = field(default_factory=list)
    gain: str = ""

    def public(self) -> dict:
        return {"id": self.id, "title": self.title, "why": self.why, "gain": self.gain,
                "can": bool(self.steps)}


def nice(v: float) -> float:
    step = 0.5 if v < 10 else 1.0 if v < 50 else 5.0 if v < 200 else 10.0
    return round(round(v / step) * step, 2)


def _num(v: float) -> str:
    return f"{v:g}"


def analyze(profile: dict) -> list[Suggestion]:
    size = [float(v) for v in (profile.get("size_mm") or []) if v]
    if len(size) != 3:
        return []
    names = [str(n).lower() for n in profile.get("features") or []]
    lo, mid, hi = sorted(size)
    volume = float(profile.get("volume_cm3") or 0)
    has_edge_work = any(n.startswith(("fillet", "chamfer")) for n in names)
    has_shell = any(n.startswith("shell") for n in names)
    has_cut = bool(profile.get("cuts"))
    out: list[Suggestion] = []

    if lo < 1.5:
        out.append(Suggestion(
            "thin", f"Thinnest side is only {_num(lo)} mm",
            "Walls under about 1.5 mm bend and break easily and are hard to machine; thicken to at least 2 mm.",
            90))
    if not has_edge_work and lo >= 6:
        r = max(0.5, min(4.0, round(lo * 0.06 * 2) / 2))
        out.append(Suggestion(
            f"fillet-{_num(r)}", f"Round all edges with R{_num(r)}",
            "Sharp edges concentrate stress, chip, and cut hands; a small radius makes the part stronger "
            "and safer to handle.", 80, [("fillet", {"edges": "all", "radius": r})], "stronger edges"))
    if not has_shell and volume > 20 and lo >= 15 and hi / lo <= 4 and not has_cut:
        t = max(2.0, round(lo * 0.1))
        keep = 1.0
        for d in size[:2]:
            keep *= max(d - 2 * t, 0) / d
        keep *= max(size[2] - t, 0) / size[2]
        saved = int(round((1 - keep) * 100))
        if saved >= 20:
            out.append(Suggestion(
                f"shell-{_num(t)}", f"Hollow it with {_num(t)} mm walls",
                "A solid block this size wastes material and weight; walls of this thickness stay stiff.",
                70, [("shell", {"thickness": t, "open": "top"})], f"about {saved}% less material"))
    if hi / mid > 4 and hi / lo > 8 and lo >= 1.5:
        out.append(Suggestion(
            "slender", f"Very slender part, {_num(hi)} by {_num(lo)} mm",
            "Long thin sections flex and vibrate; add a rib, thicken the thin side, or support it in the middle.",
            60))
    if lo < 0.15 * hi and lo >= 1.5 and not has_cut:
        out.append(Suggestion(
            "plate-holes", "Plate has no mounting holes",
            "Flat plates are normally fixed with holes; say how many and what diameter and I will add them.", 50))
    for axis, v in zip("xyz", size):
        n = nice(v)
        if n > 0 and 0.05 < abs(v - n) <= 0.03 * v:
            out.append(Suggestion(
                f"snap-{axis}-{_num(n)}", f"Round {axis.upper()} from {_num(round(v, 2))} to {_num(n)} mm",
                "Standard sizes match stock material and off-the-shelf fasteners and are cheaper to make.",
                40, [("resize", {"axis": axis, "value": n})], "standard size"))
    out.sort(key=lambda s: -s.priority)
    return out


class Copilot:
    def __init__(self):
        self._lock = threading.Lock()
        self.items: dict[str, Suggestion] = {}
        self.dismissed: set[str] = set()
        self.spoken: set[str] = set()
        self.speaker: Optional[Callable[[str], None]] = None

    def update(self, profile: dict) -> list[Suggestion]:
        found = [s for s in analyze(profile) if s.id not in self.dismissed]
        with self._lock:
            self.items = {s.id: s for s in found}
        self._publish()
        self._speak(found)
        return found

    def top(self) -> list[Suggestion]:
        with self._lock:
            return list(self.items.values())[:MAX_SHOWN]

    def find(self, key) -> Optional[Suggestion]:
        with self._lock:
            items = list(self.items.values())
        if key in (None, "", 0, "0"):
            return items[0] if items else None
        for s in items:
            if s.id == str(key):
                return s
        try:
            return items[int(key) - 1]
        except (ValueError, IndexError):
            return None

    def dismiss(self, key) -> bool:
        s = self.find(key)
        if not s:
            return False
        with self._lock:
            self.dismissed.add(s.id)
            self.items.pop(s.id, None)
        self._publish()
        return True

    def describe(self) -> str:
        items = self.top()
        if not items:
            return "No improvements to suggest right now."
        return " ".join(f"{i}. {s.title}: {s.why}" + (f" ({s.gain})" if s.gain else "")
                        for i, s in enumerate(items, 1))

    def _speak(self, found: list[Suggestion]) -> None:
        if not self.speaker:
            return
        for s in found[:1]:
            if s.priority >= SPEAK_FROM and s.id not in self.spoken:
                self.spoken.add(s.id)
                try:
                    self.speaker(f"Suggestion: {s.title}. {s.why} Say accept and I will do it.")
                except Exception:
                    pass

    def _publish(self) -> None:
        try:
            from core.hud_state import STATE

            STATE.update(copilot=[s.public() for s in self.top()])
        except Exception:
            pass


_COPILOT: Optional[Copilot] = None


def copilot() -> Copilot:
    global _COPILOT
    if _COPILOT is None:
        _COPILOT = Copilot()
    return _COPILOT

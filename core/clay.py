"""The hand modelling desk: simple bodies on the HUD that the user pulls, moves,
turns and scales with the hands, and that voice adds, sizes and combines.

This module owns the scene. The HUD draws it and sends back what a hand did;
voice (plugins/clay.py) changes it directly; core/inventor/clay.py turns it
into a real part. Lengths are millimetres, Z is up, positions are centres and
turns are quaternions [x, y, z, w]. A body the user has sculpted is "free": it
also carries the points of its skin (core/clay_net.py) and the shape it began as.
"""
from __future__ import annotations

import copy
import json
import math
import re
import threading
from pathlib import Path
from typing import Optional

from core import clay_net
from core.hud_state import STATE

FILE = Path.home() / ".vortis" / "clay.json"
KINDS = ("box", "cylinder", "cone", "sphere")
ROLES = ("solid", "cut")
FREE = "free"
TOOLS = ("clay", "smooth", "pull", "move", "lift", "turn")
BRUSHES = (0.18, 0.35, 0.6)     # reach of a finger, as a share of the body's longest side
VIEWS = ("in", "out", "fit", "front", "back", "left", "right", "top", "iso")
SNAPS = (0.5, 1.0, 5.0, 10.0)
DEFAULT_SIZE = {"box": (40, 40, 40), "cylinder": (30, 30, 40), "cone": (40, 40, 40), "sphere": (40, 40, 40)}
MIN_MM, MAX_MM, FAR_MM = 0.5, 2000.0, 5000.0
MAX_PARTS = 40
HISTORY = 60
GAP = 10.0
CUT_OVER = 2.0      # a hole made through a body sticks out this much on each side

# Spoken names of the bodies, English and Serbian (with and without diacritics).
KIND_WORDS = {
    "box": "box", "cube": "box", "block": "box", "plate": "box", "kocka": "box", "kocku": "box", "kvadar": "box",
    "ploca": "box", "ploča": "box", "plocu": "box", "ploču": "box",
    "cylinder": "cylinder", "rod": "cylinder", "disc": "cylinder", "disk": "cylinder", "hole": "cylinder",
    "valjak": "cylinder", "cilindar": "cylinder", "rupa": "cylinder", "rupu": "cylinder",
    "cone": "cone", "kupa": "cone", "kupu": "cone", "konus": "cone",
    "sphere": "sphere", "ball": "sphere", "lopta": "sphere", "loptu": "sphere", "sfera": "sphere", "kugla": "sphere",
    "kuglu": "sphere", "sferu": "sphere",
}
CURRENT_WORDS = ("", "it", "this", "that", "selected", "ovo", "to", "nju", "njega", "izabrano")


class ClayError(ValueError):
    pass


def made_as(p: dict) -> str:
    """The simple shape a body is or began as."""
    return p.get("base") or p["kind"]


def kind_of(word: str) -> Optional[str]:
    return KIND_WORDS.get(" ".join(str(word or "").lower().split()))


def number(value, what: str = "value") -> float:
    try:
        out = float(str(value).replace(",", ".").replace("mm", "").strip())
    except (TypeError, ValueError):
        raise ClayError(f"{what} '{value}' is not a number") from None
    if not math.isfinite(out):
        raise ClayError(f"{what} is not a number")
    return out


def shaped(kind: str, size) -> list:
    """Sizes a body of this kind can have: round ones stay round."""
    s = [min(MAX_MM, max(MIN_MM, number(v, "size"))) for v in size]
    if len(s) != 3:
        raise ClayError("a size needs three numbers")
    if kind in ("cylinder", "cone"):
        s[1] = s[0]
    elif kind == "sphere":
        s[1] = s[2] = s[0]
    return [round(v, 3) for v in s]


def unit_quat(q) -> list:
    q = [number(v, "turn") for v in q]
    n = math.sqrt(sum(v * v for v in q)) if len(q) == 4 else 0.0
    if n < 1e-6:
        raise ClayError("a turn needs four numbers")
    return [round(v / n, 9) for v in q]


def quat_mul(a, b) -> list:
    ax, ay, az, aw = a
    bx, by, bz, bw = b
    return [aw * bx + ax * bw + ay * bz - az * by, aw * by - ax * bz + ay * bw + az * bx,
            aw * bz + ax * by - ay * bx + az * bw, aw * bw - ax * bx - ay * by - az * bz]


def axes_of(q) -> list:
    """The body's own x, y and z directions in the scene."""
    n = math.sqrt(sum(v * v for v in q))
    x, y, z, w = (v / n for v in q)
    cols = [(1 - 2 * (y * y + z * z), 2 * (x * y + z * w), 2 * (x * z - y * w)),
            (2 * (x * y - z * w), 1 - 2 * (x * x + z * z), 2 * (y * z + x * w)),
            (2 * (x * z + y * w), 2 * (y * z - x * w), 1 - 2 * (x * x + y * y))]
    # Quarter turns are stored with nine digits; bring them back to exact ones.
    return [tuple(float(round(v)) if abs(v - round(v)) < 1e-7 else v for v in c) for c in cols]


def half_extent(p: dict) -> tuple:
    """Half of the box around a body in scene directions (exact for a box, a little large for round ones)."""
    if p["kind"] == "sphere":
        return (p["size"][0] / 2,) * 3
    ax = axes_of(p["quat"])
    return tuple(sum(abs(ax[i][k]) * p["size"][i] / 2 for i in range(3)) for k in range(3))


def bounds(parts: list) -> Optional[tuple]:
    if not parts:
        return None
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    for p in parts:
        h = half_extent(p)
        for k in range(3):
            lo[k], hi[k] = min(lo[k], p["pos"][k] - h[k]), max(hi[k], p["pos"][k] + h[k])
    return lo, hi


def size_text(p: dict) -> str:
    s = p["size"]
    if p["kind"] == "sphere":
        return f"diameter {s[0]:g} mm"
    if p["kind"] in ("cylinder", "cone"):
        return f"diameter {s[0]:g}, height {s[2]:g} mm"
    return f"{s[0]:g} x {s[1]:g} x {s[2]:g} mm"


def describe(p: dict) -> str:
    kind = "cut, " if p["role"] == "cut" else ""
    return f"{p['name']} ({kind}{'sculpted, ' if p['kind'] == FREE else ''}{size_text(p)})"


def skin(p: dict):
    """Points of a body's skin in mm around its own centre, for a sculpted or a simple one."""
    base = made_as(p)
    return clay_net.points(base, p["net"] if p["kind"] == FREE else clay_net.skin(base)[0], p["size"])


def skins() -> dict:
    """Every simple shape as points and patches, so a screen can start sculpting without asking."""
    return {b: {**clay_net.layout(b), "pts": clay_net.fresh(b)} for b in clay_net.BASES}


class Desk:
    def __init__(self, path: Optional[Path] = None):
        self.path = path or FILE
        self._lock = threading.RLock()
        self.parts: list = []
        self.sel = ""
        self.tool = "clay"
        self.snap = 1.0
        self.open = False
        self.busy = ""
        self.name = ""
        self.brush = 1
        self.mirror = False
        self.link = ""          # what Inventor is doing with this desk: "", "starting", "live"
        self.cam: list = [0, ""]
        self.follow = None      # core.inventor.clay_live: called with (parts, still in the hand)
        self.v = 0
        self._n = 0
        self._undo: list = []
        self._redo: list = []
        self._load()

    # ── Keeping and showing ────────────────────────────────────────────────
    def _load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            parts = []
            for p in data["parts"][:MAX_PARTS]:
                if p["kind"] in (*KINDS, FREE) and p["role"] in ROLES:
                    free = {}
                    if p["kind"] == FREE:
                        clay_net.points(p["base"], p["net"])
                        free = {"base": p["base"], "net": tuple(p["net"])}
                    parts.append({**free, "id": str(p["id"]), "name": str(p["name"]), "kind": p["kind"], "role": p["role"],
                                  "pos": [number(c) for c in p["pos"]][:3], "size": shaped(p["kind"], p["size"]),
                                  "quat": unit_quat(p["quat"])})
            self.parts = parts
            self._n = int(data.get("n") or len(parts))
            self.name = str(data.get("name") or "")
        except (OSError, ValueError, KeyError, TypeError):
            pass

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".part")
            tmp.write_text(json.dumps({"n": self._n, "name": self.name, "parts": self.parts}), encoding="utf-8")
            tmp.replace(self.path)
        except OSError as e:
            print(f"[Clay] not saved: {e}")

    def publish(self) -> None:
        with self._lock:
            self.v += 1
            data = {"open": self.open, "v": self.v, "parts": copy.deepcopy(self.parts), "sel": self.sel,
                    "tool": self.tool, "snap": self.snap, "busy": self.busy, "name": self.name, "brush": self.brush,
                    "mirror": self.mirror, "link": self.link, "cam": list(self.cam)}
            if self.open:
                try:
                    from core.hud_mirror import access_key

                    data["key"] = access_key()
                except Exception:
                    pass
            STATE.update(clay=data)

    def show(self) -> None:
        """On the screen, in place of a document or the Inventor hologram."""
        with self._lock:
            if not self.open:
                self.open = True
                holo = STATE.get("holo") or {}
                fields = {"doc": None}
                if holo.get("open"):
                    fields["holo"] = dict(holo, open=False, auto=False)
                fields["clay_skins"] = skins()
                STATE.update(**fields)
            self.publish()

    def hide(self) -> bool:
        with self._lock:
            was, self.open = self.open, False
            if was and self.follow:
                from core.inventor import clay_live

                clay_live.stop(self)
            if was:
                self.publish()
            return was

    def set_busy(self, text: str) -> None:
        with self._lock:
            self.busy = text
            self.publish()

    # ── History ────────────────────────────────────────────────────────────
    def _snapshot(self) -> tuple:
        return copy.deepcopy(self.parts), self.sel

    def _mark(self) -> None:
        self._undo.append(self._snapshot())
        del self._undo[:-HISTORY]
        self._redo.clear()

    def _changed(self) -> None:
        if self.sel and not any(p["id"] == self.sel for p in self.parts):
            self.sel = self.parts[-1]["id"] if self.parts else ""
        self._save()
        self.publish()
        self._tell(self.parts, False)

    def _tell(self, parts: list, moving: bool) -> None:
        if self.follow:
            try:
                self.follow(copy.deepcopy(parts), moving)
            except Exception as e:
                print(f"[Clay] Inventor: {e}")

    def undo(self) -> bool:
        return self._step(self._undo, self._redo)

    def redo(self) -> bool:
        return self._step(self._redo, self._undo)

    def _step(self, src: list, dst: list) -> bool:
        with self._lock:
            if not src:
                return False
            dst.append(self._snapshot())
            self.parts, self.sel = src.pop()
            self._changed()
            return True

    # ── Finding ────────────────────────────────────────────────────────────
    def get(self, pid: str) -> dict:
        for p in self.parts:
            if p["id"] == pid:
                return p
        raise ClayError("that body is not on the desk any more")

    def find(self, said: str = "") -> dict:
        """A body by the user's words: its name, its kind, or the selected one."""
        with self._lock:
            if not self.parts:
                raise ClayError("the desk is empty; add a body first")
            text = " ".join(str(said or "").lower().split())
            if text in CURRENT_WORDS:
                return self.get(self.sel) if self.sel else self.parts[-1]
            for p in self.parts:
                if text in (p["name"].lower(), p["id"]):
                    return p
            m = re.fullmatch(r"(.+?)\s*(\d+)?", text)
            kind = kind_of(m.group(1))
            if kind:
                same = [p for p in self.parts if made_as(p) == kind]
                if m.group(2):
                    same = [p for p in same if p["name"].endswith(f" {m.group(2)}")]
                if same:
                    chosen = [p for p in same if p["id"] == self.sel]
                    return (chosen or same)[-1]
            raise ClayError(f"there is no '{said}'; on the desk: " + ", ".join(p["name"] for p in self.parts))

    # ── Changing ───────────────────────────────────────────────────────────
    def add(self, kind: str, role: str = "solid", size: Optional[dict] = None, at: Optional[dict] = None,
            on: Optional[str] = None) -> dict:
        kind = kind if kind in KINDS else kind_of(kind) or ""
        if not kind:
            raise ClayError(f"bodies are {', '.join(KINDS)}")
        if role not in ROLES:
            raise ClayError("a body is solid or cut")
        with self._lock:
            if len(self.parts) >= MAX_PARTS:
                raise ClayError(f"the desk holds {MAX_PARTS} bodies")
            solids = [p for p in self.parts if p["role"] == "solid"]
            if role == "cut" and not solids:
                raise ClayError("there is no body to cut yet")
            base = self.find(on) if on else None
            if role == "cut" and base is None:
                base = self.get(self.sel) if any(p["id"] == self.sel for p in solids) else solids[-1]
            dims = list(DEFAULT_SIZE[kind])
            if role == "cut":
                dims[0] = dims[1] = max(1.0, float(round(min(base["size"][:2]) / 3)))
                if kind in ("box", "cylinder"):
                    dims[2] = 2 * half_extent(base)[2] + 2 * CUT_OVER
            part = {"id": "", "name": "", "kind": kind, "role": role, "pos": [0.0, 0.0, 0.0],
                    "size": shaped(kind, dims), "quat": [0.0, 0.0, 0.0, 1.0]}
            part["size"] = self._sized(part, size or {})
            up = part["size"][2] / 2
            if role == "cut":
                part["pos"] = list(base["pos"])
            elif base is not None:
                part["pos"] = [base["pos"][0], base["pos"][1], base["pos"][2] + half_extent(base)[2] + up]
            elif self.parts:
                part["pos"] = [bounds(self.parts)[1][0] + GAP + part["size"][0] / 2, 0.0, up]
            else:
                part["pos"] = [0.0, 0.0, up]
            for i, k in enumerate("xyz"):
                if at and at.get(k) not in (None, ""):
                    part["pos"][i] = number(at[k], k)
            part["pos"] = self._placed(part["pos"])
            self._mark()
            self._n += 1
            count = 1 + max((int(p["name"].rsplit(" ", 1)[1]) for p in self.parts if made_as(p) == kind), default=0)
            part.update(id=f"b{self._n}", name=f"{kind.capitalize()} {count}")
            self.parts.append(part)
            self.sel = part["id"]
            self._changed()
            return copy.deepcopy(part)

    @staticmethod
    def _sized(p: dict, size: dict) -> list:
        s = list(p["size"])
        for key, i in (("width", 0), ("depth", 1), ("height", 2)):
            if size.get(key) not in (None, ""):
                v = number(size[key], key)
                if v <= 0:
                    raise ClayError(f"the {key} must be greater than zero")
                s[i] = v
                if i == 1 and p["kind"] in ("cylinder", "cone", "sphere"):
                    s[0] = v
                if i == 2 and p["kind"] == "sphere":
                    s[0] = v
        if size.get("diameter") not in (None, ""):
            v = number(size["diameter"], "diameter")
            if v <= 0:
                raise ClayError("the diameter must be greater than zero")
            if p["kind"] == "box":
                raise ClayError("a box has width, depth and height, not a diameter")
            s[0] = v
            if p["kind"] == FREE:
                s[1] = v
        return shaped(p["kind"], s)

    @staticmethod
    def _placed(pos) -> list:
        pos = [number(c, "position") for c in pos]
        if len(pos) != 3:
            raise ClayError("a position needs three numbers")
        return [round(min(FAR_MM, max(-FAR_MM, c)), 3) for c in pos]

    def resize(self, target: str, size: dict, factor=None) -> dict:
        """New sizes said by voice. The body keeps standing where it stands: its lower end stays."""
        with self._lock:
            p = self.find(target)
            if factor not in (None, ""):
                f = number(factor, "scale")
                if f <= 0:
                    raise ClayError("the scale must be greater than zero")
                new = shaped(p["kind"], [v * f for v in p["size"]])
            else:
                new = self._sized(p, size)
            if new == p["size"]:
                raise ClayError(f"{describe(p)} already has that size" if any(size.values()) or factor
                                else "say a width, depth, height or diameter in mm")
            up = axes_of(p["quat"])[2]
            grow = (new[2] - p["size"][2]) / 2 * (-1 if up[2] < 0 else 1)
            self._mark()
            p["pos"] = self._placed([c + u * grow for c, u in zip(p["pos"], up)])
            p["size"] = new
            self.sel = p["id"]
            self._changed()
            return copy.deepcopy(p)

    def move(self, target: str, by: dict, on: Optional[str] = None, center: bool = False) -> dict:
        with self._lock:
            p = self.find(target)
            pos = list(p["pos"])
            if on:
                base = self.find(on)
                if base["id"] == p["id"]:
                    raise ClayError("say which body it goes on")
                pos = [base["pos"][0], base["pos"][1], base["pos"][2] if center
                       else base["pos"][2] + half_extent(base)[2] + half_extent(p)[2]]
            for i, k in enumerate("xyz"):
                if by.get(k) not in (None, ""):
                    pos[i] += number(by[k], k)
            pos = self._placed(pos)
            if pos == p["pos"]:
                raise ClayError("it is already there; say how far to move it in mm")
            self._mark()
            p["pos"] = pos
            self.sel = p["id"]
            self._changed()
            return copy.deepcopy(p)

    def turn(self, target: str, axis: str, angle) -> dict:
        axis = str(axis or "z").lower()
        if axis not in ("x", "y", "z"):
            raise ClayError("turn about x, y or z")
        half = math.radians(number(angle, "angle")) / 2
        q = [0.0, 0.0, 0.0, math.cos(half)]
        q["xyz".index(axis)] = math.sin(half)
        with self._lock:
            p = self.find(target)
            self._mark()
            p["quat"] = unit_quat(quat_mul(q, p["quat"]))
            self.sel = p["id"]
            self._changed()
            return copy.deepcopy(p)

    def role(self, target: str, role: str) -> dict:
        if role not in ROLES:
            raise ClayError("a body is solid or cut")
        with self._lock:
            p = self.find(target)
            if p["role"] != role:
                self._mark()
                p["role"] = role
                self.sel = p["id"]
                self._changed()
            return copy.deepcopy(p)

    def duplicate(self, target: str = "") -> dict:
        with self._lock:
            src = self.find(target)
            at = {"x": src["pos"][0] + 2 * half_extent(src)[0] + GAP, "y": src["pos"][1], "z": src["pos"][2]}
            made = self.add(made_as(src), src["role"], at=at, on=src["id"])
            p = self.get(made["id"])
            p.update({k: copy.deepcopy(src[k]) for k in ("kind", "base", "net", "size", "quat") if k in src})
            self._changed()
            return copy.deepcopy(p)

    def delete(self, target: str = "") -> dict:
        with self._lock:
            p = self.find(target)
            self._mark()
            self.parts.remove(p)
            self._changed()
            return p

    def clear(self) -> bool:
        with self._lock:
            if not self.parts:
                return False
            self._mark()
            self.parts, self.sel, self.name = [], "", ""
            self._changed()
            return True

    def select(self, pid: str) -> None:
        with self._lock:
            if pid:
                self.get(pid)
            if pid != self.sel:
                self.sel = pid
                self.publish()

    def set_tool(self, tool: str) -> None:
        if tool not in TOOLS:
            raise ClayError(f"tools are {', '.join(TOOLS)}")
        with self._lock:
            self.tool = tool
            self.publish()

    def set_snap(self, step) -> float:
        want = number(step, "step")
        with self._lock:
            self.snap = min(SNAPS, key=lambda s: abs(s - want))
            self.publish()
            return self.snap

    def shape(self, pid: str, pos, size, quat) -> None:
        """What a hand left behind when it let go of a body."""
        with self._lock:
            p = self.get(pid)
            new = {"pos": self._placed(pos), "size": shaped(p["kind"], size), "quat": unit_quat(quat)}
            if all(p[k] == v for k, v in new.items()):
                return
            self._mark()
            p.update(new)
            self.sel = pid
            self._changed()

    # ── Sculpting ──────────────────────────────────────────────────────────
    def _reskin(self, p: dict, base: str, mm) -> None:
        """Give a body a new skin, in mm around its present centre. Its size and centre follow the skin."""
        net, size, mid = clay_net.settle(mm)
        if min(size) < MIN_MM or max(size) > MAX_MM:
            raise ClayError(f"a body stays between {MIN_MM:g} and {MAX_MM:g} mm")
        if clay_net.volume(base, clay_net.points(base, net, size)) <= 0:
            raise ClayError("that would turn the body inside out")
        axes = axes_of(p["quat"])
        pos = self._placed([c + sum(axes[i][k] * mid[i] for i in range(3)) for k, c in enumerate(p["pos"])])
        self._mark()
        p.update(kind=FREE, base=base, net=net, size=[round(v, 3) for v in size], pos=pos)
        self.sel = p["id"]

    def sculpt(self, pid: str, net) -> None:
        """What the fingers left behind: every point of the skin in mm around the body's centre."""
        with self._lock:
            p = self.get(pid)
            base = made_as(p)
            try:
                self._reskin(p, base, clay_net.points(base, net))
            except clay_net.NetError as e:
                raise ClayError(str(e)) from None
            self._changed()

    def form(self, target: str, op: str, amount=None, side: str = "", radius=None) -> dict:
        """A change of the whole skin by voice: smooth, round, taper, twist, bend, bulge or push a side."""
        with self._lock:
            p = self.find(target)
            base = made_as(p)
            amount = None if amount in (None, "") else number(amount, "amount")
            radius = None if radius in (None, "") else max(MIN_MM, number(radius, "radius"))
            try:
                self._reskin(p, base, clay_net.form(base, skin(p), op, amount, str(side or "").lower(), radius))
            except clay_net.NetError as e:
                raise ClayError(str(e)) from None
            self._changed()
            return copy.deepcopy(p)

    def set_brush(self, size) -> int:
        words = {"small": 0, "s": 0, "medium": 1, "m": 1, "large": 2, "big": 2, "l": 2}
        with self._lock:
            text = str(size).lower()
            step = {"bigger": 1, "smaller": -1}.get(text)
            if step is None and text not in words:
                raise ClayError("a brush is small, medium or large")
            self.brush = words[text] if step is None else min(2, max(0, self.brush + step))
            self.publish()
            return self.brush

    def set_mirror(self, on: bool) -> None:
        with self._lock:
            self.mirror = bool(on)
            self.publish()

    def look(self, view: str) -> None:
        if view not in VIEWS:
            raise ClayError(f"views are {', '.join(VIEWS)}")
        with self._lock:
            self.cam = [self.cam[0] + 1, view]
            self.publish()

    def set_link(self, text: str) -> None:
        with self._lock:
            if text != self.link:
                self.link = text
                self.publish()

    def replace(self, name: str, bodies: list) -> list:
        """A whole starting model at once; one undo brings the old desk back."""
        made = []
        for b in bodies[:MAX_PARTS]:
            kind = b["kind"] if b["kind"] in KINDS else kind_of(b["kind"])
            if not kind:
                raise ClayError(f"bodies are {', '.join(KINDS)}")
            count = 1 + sum(1 for m in made if m["kind"] == kind)
            made.append({"id": f"b{self._n + len(made) + 1}", "name": f"{kind.capitalize()} {count}", "kind": kind,
                         "role": "cut" if b.get("role") == "cut" else "solid", "pos": self._placed(b["pos"]),
                         "size": shaped(kind, b["size"]), "quat": unit_quat(b.get("quat") or (0, 0, 0, 1))})
        if not any(m["role"] == "solid" for m in made):
            raise ClayError("the model has no solid body")
        with self._lock:
            self._mark()
            self._n += len(made)
            self.parts, self.name = made, " ".join(str(name or "").split())[:60]
            self.sel = next(m["id"] for m in made if m["role"] == "solid")
            self._changed()
            return copy.deepcopy(made)

    def moving(self, m: dict) -> None:
        """A body while a hand still holds it: nothing is kept, only Inventor is told."""
        if not self.follow:
            return
        parts = copy.deepcopy(self.parts)
        p = next((q for q in parts if q["id"] == m.get("id")), None)
        if p is None:
            return
        if m.get("net"):
            base = made_as(p)
            mm = clay_net.points(base, m["net"])
            p.update(kind=FREE, base=base, net=tuple(mm.ravel().tolist()), size=[1.0, 1.0, 1.0])
        else:
            p.update(pos=self._placed(m["pos"]), size=shaped(p["kind"], m["size"]), quat=unit_quat(m["quat"]))
        self._tell(parts, True)

    def scene(self) -> list:
        with self._lock:
            return copy.deepcopy(self.parts)

    def summary(self) -> str:
        with self._lock:
            if not self.parts:
                return "The desk is empty."
            sel = next((p["name"] for p in self.parts if p["id"] == self.sel), "")
            title = f"{self.name}: " if self.name else ""
            lo, hi = bounds(self.parts)
            return (f"On the desk: {title}" + ", ".join(describe(p) for p in self.parts)
                    + f". Overall {hi[0] - lo[0]:g} x {hi[1] - lo[1]:g} x {hi[2] - lo[2]:g} mm."
                    + (f" Selected: {sel}." if sel else "") + (" Inventor follows live." if self.link == "live" else ""))

    # ── From the HUD ───────────────────────────────────────────────────────
    def touch(self, m: dict) -> None:
        """One action from a screen. The TV and the phone show the same HUD and follow the same
        hand, so a change carries the version it was made on and only the first one counts."""
        op = str(m.get("op") or "")
        with self._lock:
            if op == "close":
                self.hide()
                return
            if op == "moving":
                if m.get("v") == self.v and m.get("source") != "remote":
                    self.moving(m)
                return
            if m.get("v") != self.v:
                self.publish()
                return
            if op == "shape":
                self.shape(str(m.get("id") or ""), m.get("pos") or (), m.get("size") or (), m.get("quat") or ())
            elif op == "sculpt":
                self.sculpt(str(m.get("id") or ""), m.get("net") or ())
            elif op == "brush":
                self.brush = (self.brush + 1) % len(BRUSHES)
                self.publish()
            elif op == "mirror":
                self.set_mirror(not self.mirror)
            elif op == "live":
                threading.Thread(target=follow, args=(not self.link,), daemon=True, name="clay-live").start()
            elif op == "select":
                self.select(str(m.get("id") or ""))
            elif op == "tool":
                self.set_tool(str(m.get("tool") or ""))
            elif op == "add":
                self.add(str(m.get("kind") or ""))
            elif op == "role":
                p = self.find("")
                self.role(p["id"], "solid" if p["role"] == "cut" else "cut")
            elif op == "copy":
                self.duplicate()
            elif op == "delete":
                self.delete()
            elif op == "undo":
                self.undo()
            elif op == "redo":
                self.redo()
            elif op == "inventor":
                threading.Thread(target=to_inventor, daemon=True, name="clay-inventor").start()
            else:
                raise ClayError(f"unknown action '{op}'")


_DESK: Optional[Desk] = None
_DESK_LOCK = threading.Lock()


def desk() -> Desk:
    global _DESK
    with _DESK_LOCK:
        if _DESK is None:
            _DESK = Desk()
        return _DESK


def is_open() -> bool:
    return _DESK is not None and _DESK.open


def open_desk() -> Desk:
    d = desk()
    d.show()
    try:
        from core.gesture_modes import set_mode

        set_mode("hud", sticky=False)
    except Exception as e:
        print(f"[Clay] gestures: {e}")
    if not d.link:
        threading.Thread(target=_follow_running, daemon=True, name="clay-live").start()
    return d


def _follow_running() -> None:
    """Follow in Inventor by itself only when Inventor is already up; starting it slows the hands down."""
    try:
        from core.inventor.com import inventor_pids

        if inventor_pids() and is_open():
            follow(True)
    except Exception as e:
        print(f"[Clay] Inventor: {e}")


def to_inventor(name: str = "") -> str:
    """Build the desk as a new Inventor part. Takes as long as Inventor takes; call it off the UI thread."""
    d = desk()
    parts = d.scene()
    if not any(p["role"] == "solid" for p in parts):
        return "Not done: there is no solid body on the desk."
    with d._lock:
        if d.busy:
            return "Inventor is still building the previous one."
        d.busy = "BUILDING IN INVENTOR"
        d.publish()
    try:
        from core.inventor.service import service

        text = service().run("from_clay", {"parts": parts, "name": name or d.name})
    except Exception as e:
        text = f"Not done: {e}."
    finally:
        d.set_busy("")
    if text.startswith("Built"):
        STATE.toast("INVENTOR · PART READY")
        _front()
    else:
        STATE.toast(text.upper()[:60])
    return text


def _front() -> None:
    """Bring Inventor to the front, so the user sees the part they asked for."""
    try:
        from core import appidentity

        found = appidentity.running("inventor")
        if found:
            appidentity.focus(found[0])
    except Exception as e:
        print(f"[Clay] Inventor window: {e}")


def follow(on: bool, name: str = "") -> str:
    """Let Inventor show every change as it is made. Starting it can take as long as Inventor needs."""
    from core.inventor import clay_live

    d = desk()
    return clay_live.start(d, name or d.name) if on else clay_live.stop(d)

"""Before/after benchmark of pinch handling on synthetic hands.

    python scripts/pinch_bench.py [--old-ref 8d2a6d0] [--desktop] [--json]

Each scenario is replayed through the router and a model of the HUD (or a fake
mouse for the desktop), once with the current code and once with the code of a
git ref (core/gesture_modes.py of that ref plus the HUD release rules it
shipped with), on the same frames. Counts false clicks, missed clicks, wrong
items and the delay from the fingers opening to the action.

The HUD model here mirrors gui/web_hud/hud.html (tests/test_pinch_replay.py runs
the real page on a subset to keep them honest).
"""
from __future__ import annotations

import argparse
import json
import math
import statistics
import subprocess
import sys
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import pinch_sim as sim  # noqa: E402

OLD_REF = "8d2a6d0"      # private/main just before the pinch rewrite was merged

GATE = 40.0
DEAD, OUTER = 46.0, 160.0


class FakeMouse:
    def __init__(self):
        self.down = False
        self.log = []
        self.t = 0.0
        self.pos = (0.5, 0.5)
        self.refused = ""

    def move(self, x, y):
        self.pos = (x, y)
        self.log.append(("move", self.t, x, y))

    def press(self, d):
        if d != self.down:
            self.down = d
            self.log.append(("down" if d else "up", self.t, *self.pos))

    def right_click(self):
        self.log.append(("right", self.t))

    def wheel(self, a):
        pass

    def keys(self, c):
        pass


def load_old(ref: str):
    src = subprocess.run(["git", "show", f"{ref}:core/gesture_modes.py"], cwd=ROOT, capture_output=True,
                         check=True, text=True, encoding="utf-8").stdout
    mod = types.ModuleType("old_gesture_modes")
    mod.__dict__["__name__"] = "old_gesture_modes"
    sys.modules["old_gesture_modes"] = mod
    exec(compile(src, f"{ref}:core/gesture_modes.py", "exec"), mod.__dict__)
    return mod


def pick(menu, px, py):
    if menu["gate"]:
        if math.hypot(px - menu["px"], py - menu["py"]) < GATE:
            return None
        menu["gate"] = False
    dx, dy = px - menu["x"], py - menu["y"]
    dd = math.hypot(dx, dy)
    if dd < DEAD or dd > OUTER:
        return None
    a = (math.atan2(dy, dx) + math.pi / 2 + 2 * math.pi) % (2 * math.pi)
    return int(a // (2 * math.pi / len(sim.MENU))) % len(sim.MENU)


class NewHud:
    """hud.html after this change: press opens the menu at the pointer, release
    runs what is under the pointer, cancel and a lost hand run nothing."""

    def __init__(self):
        self.menu = None
        self.down = False
        self.on = False
        self.ran = []
        self.p = (0, 0)

    def feed(self, t, ptr):
        if ptr["on"]:
            self.p = (ptr["x"] * sim.W, ptr["y"] * sim.H)
            if ptr["down"] and not self.down:
                self.down = True
                self.menu = {"x": self.p[0], "y": self.p[1], "px": self.p[0], "py": self.p[1], "gate": True}
            elif not ptr["down"] and self.down:
                self.down = False
                if ptr.get("end") != "cancel" and self.menu:
                    it = pick(self.menu, *self.p)
                    if it is not None:
                        self.ran.append((t, it))
                self.menu = None
        elif self.down:
            self.down = False
            self.menu = None


class OldHud:
    """hud.html before: a press opens the menu, a release runs the item under
    the pointer, a release over nothing leaves the menu open for a second pinch,
    and a hand that disappears while pinched is treated as a release."""

    def __init__(self):
        self.menu = None
        self.owned = False
        self.fresh = False
        self.down = False
        self.ran = []
        self.p = (0, 0)

    def _up(self, t):
        if self.menu is None:
            return
        m = self.menu
        if not self.owned:
            it = pick({**m, "gate": False}, *self.p)
            if it is not None:
                self.ran.append((t, it))
                self.menu = None
                return
            d = math.hypot(self.p[0] - m["x"], self.p[1] - m["y"])
            if not self.fresh and (d < DEAD or d > 215):
                self.menu = None
            self.fresh = False
            return
        self.owned = False
        it = pick({**m, "gate": False}, *self.p)
        if it is not None:
            self.ran.append((t, it))
        self.menu = None

    def _down(self):
        if self.menu:
            self.owned = True
            return
        self.menu = {"x": self.p[0], "y": self.p[1], "px": self.p[0], "py": self.p[1], "gate": False}
        self.fresh = True

    def feed(self, t, ptr):
        if ptr["on"]:
            self.p = (ptr["x"] * sim.W, ptr["y"] * sim.H)
            if ptr["down"] and not self.down:
                self.down = True
                self._down()
            elif not ptr["down"] and self.down:
                self.down = False
                self._up(t)
        elif self.down:
            self.down = False
            self._up(t)


def replay_hud(run, gm, hud, cfg=None):
    frames = []
    kw = {}
    if cfg is not None:
        from core.pinch import PinchMachine

        kw["_pm"] = PinchMachine(cfg, gm.to_unit)
    r = gm.Router(hud=frames.append, mode="hud", sticky=True, **kw)
    for t, lm, label, score, side in run.frames:
        n = len(frames)
        r.feed([] if lm is None else [(lm, label, score, side)], t)
        for payload in frames[n:]:
            hud.feed(t, payload["pointer"])
    return hud.ran


def replay_desktop(run, gm, cfg=None):
    kw = {}
    if cfg is not None:
        from core.pinch import PinchMachine

        kw["_pm"] = PinchMachine(cfg, gm.to_unit)
    mouse = FakeMouse()
    r = gm.Router(mouse=mouse, mode="desktop", sticky=True, air_mouse=True, **kw)
    for t, lm, label, score, side in run.frames:
        mouse.t = t
        r.feed([] if lm is None else [(lm, label, score, side)], t)
    ups = [e for e in mouse.log if e[0] == "up"]
    downs = [e for e in mouse.log if e[0] == "down"]
    if not downs:
        return "none", None
    end = ups[0][1] if ups else float("inf")
    moved = max((math.hypot(e[2] - downs[0][2], e[3] - downs[0][3]) for e in mouse.log
                 if e[0] == "move" and downs[0][1] <= e[1] <= end), default=0.0)
    kind = "drag" if moved > 0.03 else "click"
    return kind, (ups[0][1] if ups else None)


DESKTOP_INTENT = {"quick_tap": {"click"}, "pinch_centre": {"click"}, "pinch_item": {"drag"},
                  "pinch_item_slow": {"drag"}, "open_shift": {"drag"}, "tremor_hold": {"drag"}, "lost_brief": {"drag"},
                  "lost_long": {"none", "drag"}, "lost_at_release": {"none", "drag"}, "pinch_outside": {"drag"}}
DESKTOP_SCENARIOS = tuple(DESKTOP_INTENT) + ("blip", "teleport", "other_hand", "fist_thumb", "fist_during_pinch",
                                             "resting", "wave", "tremor_edge_close")
DESKTOP_INTENT.update({k: {"none"} for k in DESKTOP_SCENARIOS if k not in DESKTOP_INTENT})
DESKTOP_ITEMS = {"pinch_item", "pinch_item_slow", "open_shift", "tremor_hold", "lost_brief"}


class Tally:
    def __init__(self):
        self.runs = self.false = self.missed = self.wrong = self.ok = 0
        self.lat = []
        self.fails = []

    def add(self, key, intent, ran, t_open):
        self.runs += 1
        want = int(intent.split(":")[1]) if intent.startswith("item:") else None
        if want is None:
            if ran:
                self.false += 1
                self.fails.append((key, "false", ran))
            else:
                self.ok += 1
            return
        if not ran:
            self.missed += 1
            self.fails.append((key, "missed", ran))
        elif len(ran) > 1 or ran[0][1] != want:
            if ran[0][1] != want:
                self.wrong += 1
            else:
                self.false += 1
            self.fails.append((key, "wrong" if ran[0][1] != want else "extra", ran))
        else:
            self.ok += 1
            self.lat.append((ran[0][0] - t_open) * 1000.0)

    def add_desktop(self, key, allowed, kind, t_up, t_open):
        self.runs += 1
        if kind in allowed:
            self.ok += 1
            if kind in ("click", "drag") and t_up is not None and "none" not in allowed:
                self.lat.append((t_up - t_open) * 1000.0)
        elif kind == "none":
            self.missed += 1
            self.fails.append((key, "missed", kind))
        elif "none" in allowed or allowed == {"none"}:
            self.false += 1
            self.fails.append((key, "false", kind))
        else:
            self.wrong += 1
            self.fails.append((key, "wrong", kind))

    def row(self):
        lat = sorted(self.lat)
        med = statistics.median(lat) if lat else float("nan")
        p95 = lat[min(len(lat) - 1, int(0.95 * len(lat)))] if lat else float("nan")
        return {"runs": self.runs, "false": self.false, "missed": self.missed, "wrong": self.wrong,
                "median_ms": round(med, 1), "p95_ms": round(p95, 1)}


def pointer_stream(run, gm=None, cfg=None):
    """Pointer payloads the router sends for one synthetic run, as (time, pointer) pairs."""
    import core.gesture_modes as new

    gm = gm or new
    out = []
    kw = {}
    if cfg is not None:
        from core.pinch import PinchMachine

        kw["_pm"] = PinchMachine(cfg, gm.to_unit)
    r = gm.Router(hud=lambda p: out.append(p), mode="hud", sticky=True, **kw)
    stream = []
    for t, lm, label, score, side in run.frames:
        n = len(out)
        r.feed([] if lm is None else [(lm, label, score, side)], t)
        stream.extend((t, dict(p["pointer"])) for p in out[n:])
    return stream


def evaluate(seeds, which="new", old_ref=OLD_REF, desktop=False, fps_list=sim.FPS, scenarios=None):
    """Tally one code version over the seeds. which is "new" or "old"."""
    import core.gesture_modes as new

    gm = new if which == "new" else load_old(old_ref)
    cfg = None
    if which == "new":
        from core.pinch import load_config

        cfg = load_config()
    tally = Tally()
    scen = scenarios or (DESKTOP_SCENARIOS if desktop else sim.SCENARIOS_HUD)
    for name in scen:
        for fps in fps_list:
            for seed in seeds:
                items = range(len(sim.MENU)) if (name in (DESKTOP_ITEMS if desktop else sim.ITEM_SCENARIOS)) else (0,)
                for item in items:
                    run = sim.build(name, fps, seed, item, "desktop" if desktop else "hud")
                    key = (name, fps, seed, item)
                    if desktop:
                        kind, t_up = replay_desktop(run, gm, cfg)
                        tally.add_desktop(key, DESKTOP_INTENT[name], kind, t_up, run.t_open)
                    else:
                        hud = NewHud() if which == "new" else OldHud()
                        tally.add(key, run.intent, replay_hud(run, gm, hud, cfg), run.t_open)
    return tally


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--old-ref", default=OLD_REF)
    ap.add_argument("--desktop", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--list-fails", type=int, default=0)
    args = ap.parse_args(argv)
    rows = {}
    for split, seeds in (("tuning", sim.TUNING_SEEDS), ("held-out", sim.HELD_OUT_SEEDS)):
        for which in ("old", "new"):
            t = evaluate(seeds, which, args.old_ref, args.desktop)
            rows[f"{which}/{split}"] = t.row()
            if args.list_fails and which == "new" and split == "tuning":
                for f in t.fails[:args.list_fails]:
                    print("FAIL", split, f)
    if args.json:
        print(json.dumps(rows, indent=1))
        return rows
    print(f"{'':16}{'runs':>6}{'false':>7}{'missed':>8}{'wrong':>7}{'med ms':>8}{'p95 ms':>8}")
    for k, v in rows.items():
        print(f"{k:16}{v['runs']:>6}{v['false']:>7}{v['missed']:>8}{v['wrong']:>7}{v['median_ms']:>8}{v['p95_ms']:>8}")
    return rows


if __name__ == "__main__":
    main()

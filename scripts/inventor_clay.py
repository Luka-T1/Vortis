"""Try the modelling desk's transfer in the real Inventor, without the camera.

    python scripts/inventor_clay.py

Builds a stepped plate with a through hole, a slanted rod, a cone, a ball and a
sculpted body in new parts and leaves them open to look at. Nothing is saved.
Prints every step with its time, so a refused call can be told apart.
"""
from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import clay  # noqa: E402
from core.inventor import clay_live  # noqa: E402
from core.inventor.service import service  # noqa: E402


def scene() -> list:
    d = clay.Desk(Path(tempfile.mkdtemp()) / "clay.json")
    d.add("box", size={"width": 80, "depth": 50, "height": 20})
    d.add("cylinder", size={"diameter": 30, "height": 30}, on="Box 1")
    d.add("cylinder", "cut", {"diameter": 12, "height": 60}, at={"x": 0, "y": 0, "z": 25})
    d.add("cylinder", size={"diameter": 10, "height": 60}, at={"x": 30, "y": 0, "z": 25})
    d.turn("Cylinder 3", "y", 30)
    d.add("cone", size={"diameter": 16, "height": 20}, at={"x": -30, "y": 12, "z": 29})
    d.add("sphere", size={"diameter": 16}, at={"x": -30, "y": -12, "z": 22})
    return d.scene()


def sculpted() -> list:
    d = clay.Desk(Path(tempfile.mkdtemp()) / "clay.json")
    for i, kind in enumerate(clay.KINDS):
        d.add(kind, at={"x": i * 60, "y": 0, "z": 20})
        d.form("", "push", 8, "right")
        d.form("", "twist", 20)
    return [dict(p, name=f"Free {p['name']}") for p in d.scene()]     # both desks count from 1


def step(what: str, fn) -> bool:
    t = time.monotonic()
    try:
        out, ok = fn(), True
    except Exception as e:
        out, ok = f"{type(e).__name__}: {e}", False
    print(f"{'ok  ' if ok else 'FAIL'} {what}: {out or ''} [{(time.monotonic() - t) * 1000:.0f} ms]")
    return ok


def main() -> int:
    good = []
    call = lambda fn: service().worker.call(fn, launch=True, timeout=300)  # noqa: E731
    parts, free, hold = scene(), sculpted(), {}

    def volumes(app):
        seen = []
        clay_live.whole(app, free + parts, seen)
        bad = [f"{n}: {got:.0f} instead of {want:.0f} mm3" for n, want, got in seen if abs(got - want) > .005 * want]
        if bad:
            raise ValueError("; ".join(bad))
        return f"{len(seen)} bodies, volumes right"

    def frames(app):
        t = time.monotonic()
        for _ in range(20):
            hold["m"].show(free)
        return f"{20 / (time.monotonic() - t):.0f} pictures per second"

    good.append(step("transient solids", lambda: call(volumes)))
    good.append(step("following part", lambda: call(lambda app: hold.update(m=clay_live.Mirror(app, "clay live")))))
    if good[-1]:
        good.append(step("solid", lambda: call(lambda app: hold["m"].build(free))))
        good.append(step("moving picture", lambda: call(frames)))
        changed = [dict(free[0], net=[v * 1.02 for v in free[0]["net"]])] + free[1:]
        good.append(step("solid, one of four changed", lambda: call(lambda app: hold["m"].build(changed))))
        good.append(step("solid again", lambda: call(lambda app: hold["m"].build(free[:2]))))
        good.append(step("one feature", lambda: call(lambda app: f"{hold['m'].cd.Features.Count} feature(s)")))
    text = service().run("from_clay", {"parts": parts + free, "name": "clay test"})
    print(text)
    return 0 if all(good) and text.startswith("Built") else 1


if __name__ == "__main__":
    sys.exit(main())

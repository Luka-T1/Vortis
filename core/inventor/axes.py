from __future__ import annotations

import os
from typing import Any, Optional

TOP_VIEW_ORIENTATION = 10754

_state = {"up": "z", "verified": False, "source": "default"}


def _normalize(v: Any) -> Optional[str]:
    s = str(v or "").strip().lower().replace("-up", "").replace("_up", "")
    return s if s in ("y", "z") else None


def from_top_view(app) -> Optional[str]:
    try:
        cam = app.TransientObjects.CreateCamera()
        cam.SceneObject = app.ActiveDocument.ComponentDefinition
        cam.ViewOrientationType = TOP_VIEW_ORIENTATION
        y = abs(float(cam.Eye.Y) - float(cam.Target.Y))
        z = abs(float(cam.Eye.Z) - float(cam.Target.Z))
    except Exception:
        return None
    if max(y, z) < 1e-6 or min(y, z) > 0.2 * max(y, z):
        return None
    return "y" if y > z else "z"


def configure(app=None, override: Optional[str] = None) -> str:
    forced = _normalize(override if override is not None else os.environ.get("VORTIS_INVENTOR_UP"))
    if forced:
        _state.update(up=forced, verified=True, source="config")
        return forced
    found = from_top_view(app) if app is not None else None
    if found:
        _state.update(up=found, verified=True, source="top view")
        return found
    if app is not None:
        reset()
    return _state["up"]


def up() -> str:
    return _state["up"]


def describe() -> dict:
    return dict(_state)


def reset() -> None:
    _state.update(up="z", verified=False, source="default")


def views() -> dict:
    if _state["up"] == "y":
        return {
            "iso": ((1, 1, 1), (0, 1, 0)),
            "front": ((0, 0, 1), (0, 1, 0)),
            "back": ((0, 0, -1), (0, 1, 0)),
            "top": ((0, 1, 0), (0, 0, -1)),
            "bottom": ((0, -1, 0), (0, 0, 1)),
            "right": ((1, 0, 0), (0, 1, 0)),
            "left": ((-1, 0, 0), (0, 1, 0)),
        }
    return {
        "iso": ((1, -1, 1), (0, 0, 1)),
        "front": ((0, -1, 0), (0, 0, 1)),
        "back": ((0, 1, 0), (0, 0, 1)),
        "top": ((0, 0, 1), (0, 1, 0)),
        "bottom": ((0, 0, -1), (0, 1, 0)),
        "right": ((1, 0, 0), (0, 0, 1)),
        "left": ((-1, 0, 0), (0, 0, 1)),
    }

"""Try the modelling desk's transfer in the real Inventor, without the camera.

    python scripts/inventor_clay.py

Builds a stepped plate with a through hole, a slanted rod, a cone and a ball in
a new part and leaves it open to look at. Nothing is saved.
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import clay  # noqa: E402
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


if __name__ == "__main__":
    text = service().run("from_clay", {"parts": scene(), "name": "clay test"})
    print(text)
    sys.exit(0 if text.startswith("Built") else 1)

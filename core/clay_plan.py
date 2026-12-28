"""A starting model for a part the user names: what it usually looks like, from simple bodies.

"A motor bracket, start from a box" becomes a handful of boxes, cylinders and
cuts with sizes, which the hands then change. The answer of the model is
checked here; nothing it says reaches the desk unread.
"""
from __future__ import annotations

import math
from typing import Optional

from core import clay

MOST = 16
PROMPT = """You are a mechanical designer. Lay out the starting model of a part from simple solid bodies.

Part: {name}
Start from: {start}
Wishes: {details}

Rules:
- Millimetres. z is up, x to the right, y away from the viewer. The part stands on z = 0, centred on x = 0, y = 0.
- 1 to {most} bodies. Use as few as show the part clearly. The main body is of the kind in "Start from".
- "at" is the CENTRE of the body. "size" is [along x, along y, along z] before turning; for a cylinder or a cone
  it is [diameter, diameter, length], for a sphere [diameter, diameter, diameter].
- "axis" is where the length of a cylinder or a cone points: "z", "x" or "y".
- Bodies with "role": "solid" are joined, so let neighbours overlap by at least 1 mm.
- Bodies with "role": "cut" are taken away: holes, slots, pockets. A through hole sticks out 2 mm on both sides.
- Realistic proportions and standard screw clearances (M4 4.5, M5 5.5, M6 6.6, M8 9). Sizes the user gave are exact.

Answer with this JSON and nothing else:
{{"bodies": [{{"kind": "box|cylinder|cone|sphere", "role": "solid|cut", "at": [x, y, z], "size": [a, b, c], "axis": "z"}}]}}"""

QUARTER = math.sqrt(0.5)
AXES = {"z": (0, 0, 0, 1), "x": (0, QUARTER, 0, QUARTER), "y": (-QUARTER, 0, 0, QUARTER)}


def checked(answer) -> list:
    """The bodies of an answer that can be used; raises ClayError when it holds no solid one."""
    rows = answer.get("bodies") if isinstance(answer, dict) else answer
    out = []
    for row in rows if isinstance(rows, list) else []:
        try:
            kind = clay.kind_of(row["kind"])
            size = [abs(clay.number(v)) for v in row["size"]]
            at = [clay.number(v) for v in row["at"]]
            if not kind or len(size) != 3 or len(at) != 3 or min(size) <= 0:
                continue
            out.append({"kind": kind, "role": "cut" if row.get("role") == "cut" else "solid", "pos": at,
                        "size": size, "quat": AXES.get(str(row.get("axis") or "z").lower(), AXES["z"])})
        except (KeyError, TypeError, AttributeError, clay.ClayError):
            continue
    if not any(b["role"] == "solid" for b in out):
        raise clay.ClayError("no usable starting model came back")
    return sorted(out, key=lambda b: b["role"] == "cut")[:MOST]


def draft(name: str, start: str = "box", details: str = "", ask=None) -> list:
    if ask is None:
        from core import gemini

        def ask(prompt: str) -> Optional[dict]:
            return gemini.as_json([prompt], tier=gemini.SMART, timeout_ms=45_000)

    return checked(ask(PROMPT.format(name=name or "a simple part", start=start or "your choice",
                                     details=details or "none", most=MOST)))

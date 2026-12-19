"""Suspension points read from named work points of the open Inventor part or assembly.

A point is named after its axle and setup name, for example front_lbj or rear_wheel_center; the rocker
axis is a work axis named front_rocker_axis. Only reads, never changes the document.
"""
from __future__ import annotations

import math

from core.inventor import geom
from core.inventor.ops import ModelError

PART, ASSEMBLY = 12290, 12291
AXLES = ("front", "rear")
SAME = 0.05
Y_OUT, Z_UP = (400.0, 900.0), (120.0, 330.0)
FRAMES = {"z": ("osa Z je gore", lambda p: (p[0], p[1], p[2])),
          "y": ("osa Y je gore, pa su ose prevedene", lambda p: (p[2], p[0], p[1]))}


def _split(name: str, known: tuple) -> tuple[str, str] | None:
    axle, _, point = str(name).strip().lower().partition("_")
    return (axle, point) if axle in AXLES and point in known else None


def _sources(doc):
    """(component definition, placement or None, label) of the part, or of every part of the assembly."""
    cd = doc.ComponentDefinition
    yield cd, None, doc.DisplayName
    if doc.DocumentType == ASSEMBLY:
        leaves = cd.Occurrences.AllLeafOccurrences
        for i in range(1, leaves.Count + 1):
            occ = leaves.Item(i)
            if not occ.Suppressed:
                yield occ.Definition, occ.Transformation, occ.Name


def collect(doc, known: tuple) -> dict:
    """{(axle, point): (x, y, z)} in document axes; the same point in two parts must agree."""
    found: dict = {}
    for cd, place, label in _sources(doc):
        for items, direction in ((cd.WorkPoints, False), (cd.WorkAxes, True)):
            for i in range(1, items.Count + 1):
                item = items.Item(i)
                key = _split(item.Name, known)
                if key is None or (key[1] == "rocker_axis") != direction:
                    continue
                g = item.Line.Direction if direction else item.Point
                if place is not None:
                    g = g.Copy()
                    g.TransformBy(place)
                at = geom.vec(g) if direction else geom.tup(g)
                if key in found and math.dist(found[key][0], at) > SAME:
                    raise ModelError(f"tačka {key[0]}_{key[1]} nije na istom mestu u delovima {found[key][1]} i {label}")
                found.setdefault(key, (at, label))
    return {k: v[0] for k, v in found.items()}


def _frame(points: dict) -> str:
    centers = [p for (_, name), p in points.items() if name == "wheel_center"]
    if not centers:
        raise ModelError("nedostaje tačka front_wheel_center ili rear_wheel_center, pa se ose ne mogu odrediti")
    fits = [key for key, (_, turn) in FRAMES.items()
            if all(Y_OUT[0] <= turn(c)[1] <= Y_OUT[1] and Z_UP[0] <= turn(c)[2] <= Z_UP[1] for c in centers)]
    if len(fits) != 1:
        raise ModelError("centar točka nije na očekivanom mestu: 400 do 900 mm od sredine vozila ka točku "
                         "i 120 do 330 mm od tla, na strani pozitivne ose")
    return fits[0]


def to_rows(points: dict) -> tuple[list[dict], str]:
    """Setup rows in vehicle axes; x is counted from the wheel centre of each axle."""
    frame = _frame(points)
    note, turn = FRAMES[frame]
    rows = []
    for axle in AXLES:
        own = {name: turn(p) for (a, name), p in points.items() if a == axle}
        if not own:
            continue
        if "wheel_center" not in own:
            raise ModelError(f"nedostaje tačka {axle}_wheel_center")
        x0 = own["wheel_center"][0]
        for name, p in own.items():
            shift = 0.0 if name == "rocker_axis" else x0
            rows.append({"axle": axle, "point": name, "x": p[0] - shift, "y": p[1], "z": p[2]})
    return rows, note


def read(app, known: tuple) -> tuple[list[dict], str]:
    doc = app.ActiveDocument
    if doc is None or doc.DocumentType not in (PART, ASSEMBLY):
        raise ModelError("otvori deo ili sklop sa tačkama vešanja")
    points = collect(doc, known)
    if not points:
        raise ModelError(f"u dokumentu {doc.DisplayName} nema radnih tačaka sa imenom kao front_lbj ili rear_wheel_center")
    rows, note = to_rows(points)
    return rows, f"Iz dokumenta {doc.DisplayName}, {note}."

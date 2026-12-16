"""Parts list of the suspension and steering, with lengths taken from the hardpoints of a setup."""
from __future__ import annotations

import csv
import math
import time
from pathlib import Path

from core.formula.setup import HOME, POINTS, ROD_POINTS

LINKS = (
    ("lca_front_leg", "Donja viljuška, prednji krak", "lca_front", "lbj"),
    ("lca_rear_leg", "Donja viljuška, zadnji krak", "lca_rear", "lbj"),
    ("uca_front_leg", "Gornja viljuška, prednji krak", "uca_front", "ubj"),
    ("uca_rear_leg", "Gornja viljuška, zadnji krak", "uca_rear", "ubj"),
    ("upright", "Uspravnik, između kugli", "lbj", "ubj"),
    ("tie", "Spona", "tie_in", "tie_out"),
    ("rod", "Potisna poluga", "rod_out", "rod_in"),
    ("damper", "Amortizer, oko do oka", "spring_in", "spring_ch"),
)
AXLE = {"front": "napred", "rear": "pozadi"}
MOVED = 0.05


def bill(setup: dict) -> list[dict]:
    """One row per part; every part is made for the left and the right side."""
    rows = []
    for axle, where in AXLE.items():
        p = setup[axle]
        for key, name, a, b in LINKS:
            rows.append({"id": f"{axle}_{key}", "name": name, "axle": where, "qty": 2,
                         "length": round(math.dist(p[a], p[b]), 2), "between": f"{a} - {b}"})
    rows.append({"id": "rack", "name": "Letva volana, između unutrašnjih zglobova", "axle": "napred", "qty": 1,
                 "length": round(2 * abs(setup["front"]["tie_in"][1]), 2), "between": "tie_in levo - desno"})
    return rows


def moved_points(old: dict, new: dict) -> list[dict]:
    out = []
    for axle, where in AXLE.items():
        for point in POINTS + ROD_POINTS:
            a, b = old[axle][point], new[axle][point]
            if math.dist(a, b) > (1e-6 if point == "rocker_axis" else MOVED):
                out.append({"axle": where, "point": point, "old": list(a), "new": list(b), "shift": round(math.dist(a, b), 2)})
    return out


def changed_parts(old: dict, new: dict) -> list[dict]:
    before = {r["id"]: r["length"] for r in bill(old)}
    return [dict(r, before=before[r["id"]]) for r in bill(new) if abs(r["length"] - before[r["id"]]) > MOVED]


def export(setup: dict, home: Path | None = None) -> Path:
    folder = Path(home or HOME) / "export"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"delovi-{time.strftime('%Y%m%d-%H%M%S')}.csv"
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        out = csv.writer(f, delimiter=";")
        out.writerow(["Oznaka", "Deo", "Osovina", "Komada", "Dužina [mm]", "Između tačaka"])
        out.writerows([r["id"], r["name"], r["axle"], r["qty"], f"{r['length']:.2f}".replace(".", ","), r["between"]] for r in bill(setup))
    return path

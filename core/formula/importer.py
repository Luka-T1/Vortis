from __future__ import annotations

import copy
import csv
import math
import re
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

from core.formula import setup as setups, tire
from core.formula.setup import POINTS, ROD_POINTS, SetupError

AXLES = {"front": "front", "prednja": "front", "napred": "front", "rear": "rear", "zadnja": "rear", "pozadi": "rear"}
CENTER_Y, CENTER_Z = (400.0, 900.0), (120.0, 330.0)
FIT = (("mu_y", 0.3, 4.0), ("load_sens_y", -0.2, 0.6), ("c_y", 1.01, 1.9), ("e_y", -5.0, 0.95),
       ("k_y1", 3.0, 150.0), ("k_y2", 0.3, 10.0))
MAX_ROWS = 4000
MAX_LEAN = 0.6
MIN_R2 = 0.9


def folder(home: Path | None = None) -> Path:
    return (home or setups.HOME) / "import"


def _rows(path: Path) -> list[dict]:
    if not path.is_file():
        raise SetupError(f"nema fajla {path}")
    text = path.read_text(encoding="utf-8-sig", errors="replace")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2:
        raise SetupError(f"fajl {path.name} je prazan")
    mark = max((";", "\t", ","), key=lines[0].count)
    rows = csv.DictReader(lines, delimiter=mark)
    return [{str(k or "").strip().lower(): str(v or "").strip() for k, v in r.items() if not isinstance(v, list)}
            for r in rows]


def _value(text: str, where: str) -> float:
    try:
        value = float(text.replace(",", "."))
    except ValueError:
        raise SetupError(f"{where}: '{text}' nije broj") from None
    if not math.isfinite(value):
        raise SetupError(f"{where}: vrednost nije konačna")
    return value


def hardpoints(setup: dict, path: Path) -> tuple[dict, str]:
    return points(setup, _rows(path))


def points(setup: dict, rows: list[dict]) -> tuple[dict, str]:
    """Setup with the points of the rows (axle, point, x, y, z), whatever file or program they came from."""
    new = copy.deepcopy(setup)
    seen: dict[str, set] = {"front": set(), "rear": set()}
    for i, row in enumerate(rows, 2):
        axle = AXLES.get(row.get("axle", "").lower())
        point = row.get("point", "").lower()
        if axle is None or point not in POINTS + ROD_POINTS:
            raise SetupError(f"red {i}: nepoznata osovina ili tačka '{row.get('axle', '')} {point}'")
        if point in seen[axle]:
            raise SetupError(f"red {i}: tačka {axle} {point} je navedena dva puta")
        new[axle][point] = [_value(str(row.get(c, "")), f"red {i}, {c}") for c in "xyz"]
        seen[axle].add(point)
    for axle, names in seen.items():
        if "wheel_center" not in names:
            continue
        _, y, z = new[axle]["wheel_center"]
        if not (CENTER_Y[0] <= y <= CENTER_Y[1] and CENTER_Z[0] <= z <= CENTER_Z[1]):
            raise SetupError(f"centar točka ({axle}) je na y={y:g}, z={z:g}; očekuju se milimetri, "
                             "y od sredine vozila ka točku, z od tla naviše")
    missing = [f"{a} {p}" for a in seen for p in POINTS + ROD_POINTS if p not in seen[a]]
    done = sum(map(len, seen.values()))
    note = f"Uvezeno tačaka: {done}."
    if missing:
        note += f" Nedostaje {len(missing)}, za njih ostaje ranija vrednost kao pretpostavka: " + ", ".join(missing) + "."
    return setups.validate(new), note


def _column(row: dict, *names: str) -> str:
    for key, value in row.items():
        if re.split(r"[\s\[(]", key)[0] in names:
            return value
    return ""


def tire_data(path: Path) -> np.ndarray:
    out = []
    for row in _rows(path):
        try:
            sa, fz, fy = (float(_column(row, n).replace(",", ".")) for n in ("sa", "fz", "fy"))
            ia = float((_column(row, "ia", "camber") or "0").replace(",", "."))
        except ValueError:
            continue
        if all(map(math.isfinite, (sa, fz, fy, ia))) and abs(fz) > 50 and abs(ia) <= MAX_LEAN:
            out.append((sa, abs(fz), fy))
    if len(out) < 50:
        raise SetupError("premalo upotrebljivih redova; potrebne su kolone SA (deg), FZ (N), FY (N) i bar 50 redova "
                         "sa nagibom točka oko nule")
    data = np.array(out)
    if np.ptp(data[:, 1]) < 200:
        raise SetupError("podaci imaju samo jedno vertikalno opterećenje; potrebna su bar dva različita")
    if np.abs(data[:, 0]).max() < 4:
        raise SetupError("ugao klizanja ne prelazi 4 stepena, pa se vršno prijanjanje ne može odrediti")
    if np.sum(data[:, 0] * data[:, 2]) < 0:
        data[:, 2] *= -1
    return data[:: max(1, len(data) // MAX_ROWS)]


def fit_tire(setup: dict, path: Path) -> tuple[dict, str]:
    data = tire_data(path)
    new = copy.deepcopy(setup)
    t = new["tire"]
    t["fz0"] = float(np.median(data[:, 1]))
    lo, hi = np.array([f[1] for f in FIT]), np.array([f[2] for f in FIT])

    def model(q):
        trial = {**t, **{f[0]: float(v) for f, v in zip(FIT, q)}, "camber_loss": 0.0, "camber_shift": 0.0}
        return np.array([tire.lateral(trial, a, f) for a, f, _ in data])

    scale = float(np.std(data[:, 2])) or 1.0
    start = np.clip([t[f[0]] for f in FIT], lo + 1e-3, hi - 1e-3)
    res = least_squares(lambda q: (model(q) - data[:, 2]) / scale, start, bounds=(lo, hi), x_scale=hi - lo)
    error = model(res.x) - data[:, 2]
    r2 = 1 - float(np.sum(error ** 2) / np.sum((data[:, 2] - data[:, 2].mean()) ** 2))
    edge = [f[0] for f, v in zip(FIT, res.x) if min(v - f[1], f[2] - v) < 1e-3 * (f[2] - f[1])]
    if r2 < MIN_R2:
        raise SetupError(f"fit nije pouzdan (R² = {r2:.3f}, potrebno bar {MIN_R2}); setup nije promenjen")
    t.update({f[0]: float(v) for f, v in zip(FIT, res.x)})
    note = (f"Fit bočne sile iz {len(data)} redova: R² = {r2:.3f}, srednja greška {math.sqrt(np.mean(error ** 2)):.0f} N, "
            f"μ = {t['mu_y']:.2f} na {t['fz0']:.0f} N. Uzdužna sila i uticaj nagiba ostaju pretpostavka. "
            "Prijanjanje sa ispitne trake je obično veće nego na asfaltu.")
    if edge:
        note += " Rezultat nije pouzdan za: " + ", ".join(edge) + " (vrednost je na granici pretrage)."
    return setups.validate(new), note

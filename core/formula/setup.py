from __future__ import annotations

import copy
import math
import re
import unicodedata
from pathlib import Path

import yaml

DATA = Path(__file__).resolve().parent / "data"
HOME = Path.home() / ".vortis" / "formula"
DEFAULT = DATA / "default.yaml"
POINTS = ("lca_front", "lca_rear", "lbj", "uca_front", "uca_rear", "ubj", "tie_in", "tie_out", "wheel_center")
ROD_POINTS = ("rod_out", "rocker_pivot", "rocker_axis", "rod_in", "spring_in", "spring_ch")

LIMITS = {
    "caster": (-2, 15), "kingpin": (-2, 20), "scrub": (-60, 100), "camber": (-6, 3), "toe": (-4, 4),
    "ackermann": (-100, 200), "bump_steer": (-0.2, 0.2), "roll_center": (-100, 200),
    "mass": (100, 600), "front_weight": (0.2, 0.8), "cg_height": (100, 600), "wheelbase": (1200, 2500),
    "spring_front": (5, 300), "spring_rear": (5, 300), "arb_front": (0, 3000), "arb_rear": (0, 3000),
    "cl_a": (0, 8), "cd_a": (0, 4), "aero_front": (0.1, 0.9), "power_kw": (1, 120),
    "rack_per_rev": (20, 200), "wheel_radius": (80, 200), "mu_y": (0.2, 3), "mu_x": (0.2, 3),
    "column_friction": (0, 10),
}
VEHICLE_KEYS = ("mass", "front_weight", "cg_height", "wheelbase", "spring_front", "spring_rear", "arb_front",
                "arb_rear", "cl_a", "cd_a", "aero_front", "power_kw")
STEER_KEYS = ("rack_per_rev", "wheel_radius", "column_friction")
TIRE_KEYS = ("mu_y", "mu_x")
GEOMETRY_KEYS = ("caster", "kingpin", "scrub", "camber", "toe", "bump_steer", "roll_center")


class SetupError(ValueError):
    pass


def _point(value, where: str) -> list[float]:
    try:
        out = [float(v) for v in value]
    except (TypeError, ValueError):
        raise SetupError(f"{where} must be three numbers") from None
    if len(out) != 3 or not all(math.isfinite(v) and abs(v) < 5000 for v in out):
        raise SetupError(f"{where} must be three finite numbers in mm")
    return out


def validate(data: dict) -> dict:
    if not isinstance(data, dict):
        raise SetupError("the setup file must be a table")
    base = yaml.safe_load(DEFAULT.read_text(encoding="utf-8"))
    out = copy.deepcopy(base)
    out["name"] = str(data.get("name") or "setup")[:60]
    for axle in ("front", "rear"):
        given = data.get(axle)
        if given is None:
            continue
        if not isinstance(given, dict):
            raise SetupError(f"{axle} must be a table")
        for k, v in given.items():
            if k in POINTS or k in ROD_POINTS:
                out[axle][k] = _point(v, f"{axle}.{k}")
            elif k == "rod_on":
                if v not in ("lca", "uca", "upright"):
                    raise SetupError(f"{axle}.rod_on must be lca, uca or upright")
                out[axle][k] = v
            elif k in ("static_camber", "static_toe"):
                out[axle][k] = _number(v, f"{axle}.{k}")
            else:
                raise SetupError(f"unknown field {axle}.{k}")
    for part in ("steering", "vehicle", "tire"):
        given = data.get(part) or {}
        if not isinstance(given, dict):
            raise SetupError(f"{part} must be a table")
        for k, v in given.items():
            if k not in out[part]:
                raise SetupError(f"unknown field {part}.{k}")
            if k == "drive":
                if v not in ("rear", "front", "all"):
                    raise SetupError("vehicle.drive must be rear, front or all")
                out[part][k] = v
            else:
                out[part][k] = None if v is None and k == "ackermann" else _number(v, f"{part}.{k}")
    for part, k in (("vehicle", "mass"), ("vehicle", "wheelbase"), ("vehicle", "yaw_inertia"),
                    ("vehicle", "spring_front"), ("vehicle", "spring_rear"), ("vehicle", "tire_stiffness"),
                    ("vehicle", "power_kw"), ("tire", "fz0"), ("tire", "mu_y"), ("tire", "mu_x")):
        if out[part][k] <= 0:
            raise SetupError(f"{part}.{k} must be positive")
    if not 0 < out["vehicle"]["front_weight"] < 1:
        raise SetupError("vehicle.front_weight must be between 0 and 1")
    return out


def _number(value, where: str) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise SetupError(f"{where} must be a number") from None
    if not math.isfinite(v):
        raise SetupError(f"{where} must be finite")
    return v


def load(path: Path | str | None = None) -> dict:
    p = Path(path) if path else DEFAULT
    try:
        data = yaml.safe_load(p.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as e:
        raise SetupError(f"cannot read {p.name}: {e}") from None
    return validate(data)


def slug(name: str) -> str:
    text = str(name).lower().replace("đ", "dj")
    text = "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))
    return re.sub(r"[^a-z0-9_-]+", "-", text).strip("-")[:40]


def save(data: dict, name: str, home: Path | None = None) -> Path:
    s = slug(name)
    if not s:
        raise SetupError("the setup needs a name")
    out = validate(dict(data, name=name))
    folder = (home or HOME) / "setups"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{s}.yaml"
    tmp = path.with_suffix(".part")
    tmp.write_text(yaml.safe_dump(out, sort_keys=False, allow_unicode=True), encoding="utf-8")
    tmp.replace(path)
    return path


def missing_text(name: str, home: Path | None = None) -> str:
    saved = [n for n in names(home) if n != "default"]
    offer = ("sačuvani setupovi: " + ", ".join(saved) + ", i osnovni (default)") if saved else \
        "nema sačuvanih setupova, postoji samo osnovni (default)"
    return f"ne postoji setup '{str(name).strip()}', {offer}"


def find(name: str, home: Path | None = None) -> dict:
    s = slug(name)
    if s in ("", "default", "osnovni", "fs-default"):
        return load()
    path = (home or HOME) / "setups" / f"{s}.yaml"
    if not path.is_file():
        raise SetupError(missing_text(name, home))
    return load(path)


def names(home: Path | None = None) -> list[str]:
    folder = (home or HOME) / "setups"
    return ["default"] + sorted(p.stem for p in folder.glob("*.yaml")) if folder.is_dir() else ["default"]


def change(data: dict, key: str, value: float, axle: str = "") -> dict:
    if key not in LIMITS:
        raise SetupError(f"unknown parameter {key}")
    value = _number(value, key)
    lo, hi = LIMITS[key]
    if not lo <= value <= hi:
        raise SetupError(f"{key} must be between {lo:g} and {hi:g}")
    out = copy.deepcopy(data)
    if key in VEHICLE_KEYS:
        out["vehicle"][key] = value
        return out
    if key in STEER_KEYS:
        out["steering"][key] = value
        return out
    if key in TIRE_KEYS:
        out["tire"][key] = value
        return out
    if key == "ackermann":
        out["steering"]["ackermann"] = value
        return out
    from core.formula import kinematics

    out[axle or "front"] = kinematics.retarget(out[axle or "front"], key, value, out["vehicle"]["wheel_radius"])
    return out


def get(data: dict, key: str, axle: str = "") -> float:
    if key in VEHICLE_KEYS:
        return data["vehicle"][key]
    if key in STEER_KEYS:
        return data["steering"][key]
    if key in TIRE_KEYS:
        return data["tire"][key]
    from core.formula import kinematics, steering

    if key == "ackermann":
        return steering.effective_ackermann(data)
    c = kinematics.corner(data, axle or "front")
    return c.static()[{"camber": "camber", "toe": "toe"}.get(key, key)]

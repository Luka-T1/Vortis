from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

from core.formula.setup import DATA, HOME

USER_SOURCE = "korisnička vrednost iz limits.yaml"


@dataclass(frozen=True)
class Limit:
    key: str
    name: str
    unit: str
    lo: float | None
    hi: float | None
    source: str

    def holds(self, value: float) -> bool:
        return (self.lo is None or value >= self.lo) and (self.hi is None or value <= self.hi)

    def band(self) -> str:
        unit = f" {self.unit}" if self.unit else ""
        if self.lo is not None and self.hi is not None:
            return f"{self.lo:g} do {self.hi:g}{unit}"
        if self.hi is not None:
            return f"najviše {self.hi:g}{unit}"
        return f"najmanje {self.lo:g}{unit}"


def _read(path: Path) -> dict:
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    if not isinstance(data, dict):
        raise ValueError("limits.yaml mora biti rečnik")
    return data


def _num(x):
    return None if x is None else float(x)


def load(home: Path | None = None) -> dict[str, Limit]:
    base = _read(DATA / "limits.yaml")
    mine = Path(home or HOME) / "limits.yaml"
    user = {}
    if mine.is_file():
        try:
            user = _read(mine)
        except (OSError, ValueError, yaml.YAMLError):
            user = {}
    out = {}
    for key, row in base.items():
        over = user.get(key) if isinstance(user.get(key), dict) else {}
        merged = {**row, **{k: v for k, v in over.items() if k in ("min", "max", "unit", "name")}}
        source = row["source"] if not any(k in over for k in ("min", "max")) else over.get("source") or USER_SOURCE
        try:
            out[key] = Limit(key, str(merged["name"]), str(merged.get("unit", "")), _num(merged.get("min")),
                             _num(merged.get("max")), str(source))
        except (TypeError, ValueError):
            row = base[key]
            out[key] = Limit(key, row["name"], row.get("unit", ""), _num(row.get("min")), _num(row.get("max")), row["source"])
    return out

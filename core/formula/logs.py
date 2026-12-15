from __future__ import annotations

import csv
import io
import math
import time
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from core.formula.setup import HOME, SetupError, slug

ALIASES = {
    "time": ("time", "t", "vreme", "time s", "logger time"),
    "distance": ("distance", "dist", "lap distance", "distance on gps speed"),
    "speed": ("speed", "ground speed", "gps speed", "brzina", "corr speed", "vehicle speed", "v"),
    "latg": ("g force lat", "lateral g", "lat g", "gps latacc", "latacc", "inlineacc lat", "ay", "lateralacc", "g lat"),
    "longg": ("g force long", "longitudinal g", "long g", "gps lonacc", "lonacc", "inlineacc", "ax", "g long"),
    "steer": ("steering angle", "steered angle", "steering", "steer", "volan", "steer angle", "steerangle"),
    "throttle": ("throttle", "throttle pos", "tps", "gas"),
    "brake": ("brake pressure", "brake", "brake pres front", "kocnica"),
    "lap": ("lap", "lap number", "beacon", "krug"),
}
SPEED = {"km/h": 1 / 3.6, "kmh": 1 / 3.6, "kph": 1 / 3.6, "mph": 0.44704, "m/s": 1.0}
MAX_BYTES = 200_000_000


@dataclass
class Log:
    name: str
    channels: dict
    units: dict

    def get(self, key: str):
        return self.channels.get(key)


def _key(text: str) -> str:
    return " ".join(str(text).lower().replace("_", " ").replace(".", " ").split())


def _num(text: str, comma: bool) -> float:
    s = text.strip()
    if not s:
        return math.nan
    try:
        return float(s.replace(",", ".") if comma else s)
    except ValueError:
        return math.nan


def load(path: Path | str) -> Log:
    p = Path(path)
    try:
        if p.stat().st_size > MAX_BYTES:
            raise SetupError("the log is larger than 200 MB")
        raw = p.read_bytes()
    except OSError as e:
        raise SetupError(f"cannot read the log {p.name}: {e}") from None
    for enc in ("utf-8-sig", "cp1250", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    sample = text[:20000]
    sep = max((";", "\t", ","), key=lambda c: (sample.count(c) * (3 if c != "," else 1)))
    comma = sep != ","
    rows = [r for r in csv.reader(io.StringIO(text), delimiter=sep)]
    start = None
    for i, r in enumerate(rows):
        vals = [c for c in r if c.strip()]
        if len(vals) >= 2 and sum(math.isfinite(_num(c, comma)) for c in vals) >= 0.8 * len(vals):
            later = rows[i + 1:i + 4]
            if later and all(len(q) == len(r) for q in later):
                start = i
                break
    if not start:
        raise SetupError("no table of channels was found in the log")
    heads = [r for r in rows[:start] if len([c for c in r if c.strip()]) >= 2 and len(r) >= len(rows[start]) - 1]
    named = [r for r in heads if any(_key(c) in names for c in r for names in ALIASES.values())]
    if not named:
        raise SetupError("the log has no channel names I know (time, speed, lateral g, steering)")
    head = named[0]
    after = heads[heads.index(head) + 1:]
    units = [c.strip().strip("[]").lower() for c in after[0]] if after else []
    body = [r for r in rows[start:] if len(r) >= len(head)]
    data = np.array([[_num(c, comma) for c in r[:len(head)]] for r in body])
    channels, found = {}, {}
    for key, names in ALIASES.items():
        for i in sorted((i for i, c in enumerate(head) if _key(c) in names), key=lambda i: names.index(_key(head[i]))):
            if np.isfinite(data[:, i]).any():
                channels[key] = data[:, i]
                found[key] = units[i] if i < len(units) else ""
                break
    if "time" not in channels or "speed" not in channels:
        raise SetupError("the log needs at least time and speed")
    good = np.isfinite(channels["time"])
    channels = {k: v[good] for k, v in channels.items()}
    order = np.argsort(channels["time"], kind="stable")
    t = channels["time"][order]
    for k, v in channels.items():
        v = v[order]
        ok = np.isfinite(v)
        channels[k] = v if ok.all() else np.interp(t, t[ok], v[ok])
    channels["speed"] = channels["speed"] * SPEED.get(found["speed"], 1 / 3.6)
    for k in ("latg", "longg"):
        if k in channels and found.get(k) in ("m/s2", "m/s^2", "m/s²"):
            channels[k] = channels[k] / 9.81
    if "distance" not in channels or found.get("distance") == "km":
        scale = channels["distance"] * 1000 if "distance" in channels else None
        v = channels["speed"]
        channels["distance"] = scale if scale is not None else np.r_[0, np.cumsum((v[1:] + v[:-1]) / 2 * np.diff(t))]
    return Log(p.stem, channels, found)


def laps(log: Log) -> list[dict]:
    c = log.channels
    n = len(c["time"])
    if "lap" in c:
        cuts = [0] + [i for i in range(1, n) if round(c["lap"][i]) != round(c["lap"][i - 1])] + [n]
    else:
        back = np.where(np.diff(c["distance"]) < -20)[0] + 1
        cuts = [0, *back.tolist(), n]
    out = []
    for a, b in zip(cuts, cuts[1:]):
        if b - a < 5:
            continue
        end = min(b, n - 1)
        out.append({"start": a, "end": b, "time": float(c["time"][end] - c["time"][a]),
                    "length": float(abs(c["distance"][b - 1] - c["distance"][a]))})
    longest = max((q["length"] for q in out), default=0)
    return [q for q in out if q["length"] >= 0.9 * longest]


def balance(log: Log, steer_ratio: float, wheelbase: float) -> float | None:
    c = log.channels
    if "steer" not in c or "latg" not in c:
        return None
    ay, v = c["latg"], np.maximum(c["speed"], 1.0)
    use = (np.abs(ay) > 0.3) & (c["speed"] > 5)
    if use.sum() < 20:
        return None
    wheel = np.abs(c["steer"][use]) / steer_ratio
    need = np.degrees(wheelbase * np.abs(ay[use]) * 9.81 / v[use] ** 2)
    return float(np.polyfit(np.abs(ay[use]), wheel - need, 1)[0])


def summary(log: Log, steer_ratio: float = 4.5, wheelbase: float = 1.55) -> dict:
    ls = laps(log)
    if not ls:
        raise SetupError("no complete lap was found in the log")
    best = min(ls, key=lambda q: q["time"])
    cut = slice(best["start"], best["end"])
    c = {k: v[cut] for k, v in log.channels.items()}
    return {"name": log.name, "laps": [q["time"] for q in ls], "best": best["time"],
            "mean": float(np.mean([q["time"] for q in ls])), "spread": float(np.std([q["time"] for q in ls])),
            "vmax": float(c["speed"].max()) * 3.6, "vmin": float(c["speed"].min()) * 3.6,
            "latg": float(np.percentile(np.abs(c["latg"]), 98)) if "latg" in c else None,
            "gradient": balance(log, steer_ratio, wheelbase),
            "trace": {"d": c["distance"] - c["distance"][0], "v": c["speed"], "t": c["time"] - c["time"][0]}}


def delta(a: dict, b: dict, n: int = 200) -> dict:
    grid = np.linspace(0, 1, n)
    out = []
    for s in (a, b):
        d = s["trace"]["d"]
        u = np.maximum.accumulate(d / d[-1])
        out.append((np.interp(grid, u, s["trace"]["t"]), np.interp(grid, u, s["trace"]["v"])))
    length = float(a["trace"]["d"][-1])
    return {"d": (grid * length).tolist(), "delta": (out[1][0] - out[0][0]).tolist(),
            "va": (out[0][1] * 3.6).tolist(), "vb": (out[1][1] * 3.6).tolist()}


def _cell(text) -> str:
    return str(text).replace("|", "/").replace("\n", " ").replace("<", "").replace(">", "")[:60]


def report(a: dict, b: dict | None = None, folder: Path | None = None) -> dict:
    from core.charts import render

    folder = folder or HOME / "reports"
    folder.mkdir(parents=True, exist_ok=True)
    stem = f"{time.strftime('%Y%m%d-%H%M%S')}-{slug(a['name']) or 'a'}" + (f"-{slug(b['name']) or 'b'}" if b else "")
    rows = [a] + ([b] if b else [])

    def show(v, digits):
        return "-" if v is None else f"{v:.{digits}f}"

    lines = ["# Izveštaj posle testa", "", "| | " + " | ".join(_cell(r["name"]) for r in rows) + " |",
             "|---|" + "---|" * len(rows)]
    for label, key, digits in (("Najbolji krug [s]", "best", 3), ("Prosek [s]", "mean", 3), ("Rasipanje [s]", "spread", 3),
                               ("Najveća brzina [km/h]", "vmax", 1), ("Najmanja brzina [km/h]", "vmin", 1),
                               ("Bočno ubrzanje, 98% [g]", "latg", 2), ("Gradijent podupravljanja [deg/g]", "gradient", 2)):
        lines.append(f"| {label} | " + " | ".join(show(r[key], digits) for r in rows) + " |")
    lines.append("| Broj krugova | " + " | ".join(str(len(r["laps"])) for r in rows) + " |")
    charts, verdict = [], f"Najbolji krug je {a['best']:.3f} s."
    if b:
        d = delta(a, b)
        gain = a["best"] - b["best"]
        noise = math.hypot(a["spread"], b["spread"])
        faster = b["name"] if gain > 0 else a["name"]
        verdict = f"{_cell(faster)} je brži za {abs(gain):.3f} s u najboljem krugu."
        if min(len(a["laps"]), len(b["laps"])) < 3:
            verdict += " Krugova je malo, pa razlika nije pouzdana."
        elif abs(a["mean"] - b["mean"]) < noise:
            verdict += " Razlika proseka je manja od rasipanja krugova, pa nije pouzdana."
        charts = [render({"title": "Brzina po stazi", "x_label": "m", "y_label": "km/h", "series": [
            {"name": a["name"], "x": d["d"], "y": d["va"]}, {"name": b["name"], "x": d["d"], "y": d["vb"]}]},
            folder / f"{stem}-brzina.png"),
            render({"title": f"Razlika vremena ({b['name']} minus {a['name']})", "x_label": "m", "y_label": "s",
                    "series": [{"x": d["d"], "y": d["delta"]}]}, folder / f"{stem}-delta.png")]
    else:
        charts = [render({"title": "Brzina po stazi", "x_label": "m", "y_label": "km/h", "series": [
            {"name": a["name"], "x": a["trace"]["d"].tolist(), "y": (a["trace"]["v"] * 3.6).tolist()}]},
            folder / f"{stem}-brzina.png")]
    lines += ["", f"**Zaključak:** {verdict}", ""] + [f"![{p.stem}]({p.name})" for p in charts]
    path = folder / f"{stem}.md"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"path": path, "charts": charts, "verdict": verdict, "delta": delta(a, b) if b else None}

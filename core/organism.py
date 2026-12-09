from __future__ import annotations

import math

PARAMS = {
    "division": {"label": "Division rate", "unit": "/h", "min": 0.05, "max": 3.0, "step": 0.05, "default": 0.8,
                 "help": "how often a well fed cell divides"},
    "death": {"label": "Death rate", "unit": "/h", "min": 0.0, "max": 1.0, "step": 0.01, "default": 0.05,
              "help": "background death per hour"},
    "nutrient": {"label": "Nutrient supply", "unit": "", "min": 0.0, "max": 3.0, "step": 0.05, "default": 1.0,
                 "help": "food flowing in from the outer shell"},
    "diffusion": {"label": "Diffusion", "unit": "", "min": 0.02, "max": 0.6, "step": 0.01, "default": 0.18,
                  "help": "how fast food spreads through the space"},
    "uptake": {"label": "Uptake", "unit": "", "min": 0.05, "max": 1.0, "step": 0.01, "default": 0.35,
               "help": "how much food one cell takes per hour"},
    "temperature": {"label": "Temperature", "unit": "C", "min": 4.0, "max": 50.0, "step": 0.5, "default": 37.0,
                    "help": "speeds everything up until it gets too hot"},
    "optimum": {"label": "Optimal temperature", "unit": "C", "min": 10.0, "max": 45.0, "step": 0.5,
                "default": 37.0, "help": "where this organism grows best"},
    "mutation": {"label": "Mutation rate", "unit": "", "min": 0.0, "max": 0.3, "step": 0.005, "default": 0.02,
                 "help": "chance a daughter cell changes its traits"},
    "toxin": {"label": "Toxin / drug", "unit": "", "min": 0.0, "max": 1.0, "step": 0.01, "default": 0.0,
              "help": "kills cells that are not resistant"},
    "adhesion": {"label": "Adhesion", "unit": "", "min": 0.0, "max": 1.0, "step": 0.01, "default": 0.6,
                 "help": "how tightly cells stick together"},
    "max_cells": {"label": "Max cells", "unit": "", "min": 200, "max": 4000, "step": 100, "default": 1800,
                  "help": "upper limit to keep the PC fast"},
    "speed": {"label": "Sim speed", "unit": "x", "min": 0.1, "max": 5.0, "step": 0.1, "default": 1.0,
              "help": "simulated hours per second"},
}

PRESETS = {
    "bacteria": {"label": "Bacterial colony", "division": 1.6, "death": 0.04, "nutrient": 1.2, "uptake": 0.3,
                 "temperature": 37.0, "optimum": 37.0, "mutation": 0.03, "adhesion": 0.35, "diffusion": 0.25},
    "yeast": {"label": "Yeast culture", "division": 0.6, "death": 0.03, "nutrient": 1.0, "uptake": 0.25,
              "temperature": 30.0, "optimum": 30.0, "mutation": 0.01, "adhesion": 0.5, "diffusion": 0.2},
    "tumor": {"label": "Tumor spheroid", "division": 0.5, "death": 0.02, "nutrient": 0.8, "uptake": 0.45,
              "temperature": 37.0, "optimum": 37.0, "mutation": 0.05, "adhesion": 0.85, "diffusion": 0.1},
    "biofilm": {"label": "Biofilm under drug", "division": 1.0, "death": 0.05, "nutrient": 1.1, "uptake": 0.3,
                "temperature": 35.0, "optimum": 36.0, "mutation": 0.06, "adhesion": 0.95, "toxin": 0.45,
                "diffusion": 0.12},
}

ALIASES = {
    "divide": "division", "growth": "division", "deaths": "death", "food": "nutrient", "nutrients": "nutrient",
    "temp": "temperature", "drug": "toxin", "antibiotic": "toxin", "poison": "toxin", "mutations": "mutation",
    "sticky": "adhesion", "limit": "max_cells", "cells": "max_cells", "time": "speed",
}


def key(name: str) -> str:
    n = str(name or "").strip().lower().replace(" ", "_").replace("-", "_")
    return n if n in PARAMS else ALIASES.get(n, "")


def clamp(name: str, value) -> float:
    spec = PARAMS[name]
    v = float(value)
    if not math.isfinite(v):
        raise ValueError(f"{name} must be a number")
    v = max(spec["min"], min(spec["max"], v))
    return int(round(v)) if name == "max_cells" else round(v, 4)


def defaults() -> dict:
    return {k: v["default"] for k, v in PARAMS.items()}


def build(preset: str = "", overrides: dict | None = None) -> dict:
    p = defaults()
    chosen = PRESETS.get(str(preset or "").strip().lower())
    if chosen:
        p.update({k: v for k, v in chosen.items() if k in PARAMS})
    for name, value in (overrides or {}).items():
        k = key(name)
        if k:
            p[k] = clamp(k, value)
    return p


def temp_factor(temperature: float, optimum: float) -> float:
    q10 = 2.0 ** ((temperature - optimum) / 10.0)
    if temperature <= optimum:
        return max(0.0, q10)
    over = temperature - optimum
    return max(0.0, q10 * math.exp(-(over / 6.0) ** 2))


def project(p: dict, hours: float = 48.0, dt: float = 0.05) -> dict:
    tf = temp_factor(p["temperature"], p["optimum"])
    cap = float(p["max_cells"])
    n, dead, food, resist = 8.0, 0.0, 1.0, 0.05
    t = 0.0
    out = {"t": [], "live": [], "dead": [], "food": [], "resist": []}
    while t <= hours + 1e-9:
        out["t"].append(round(t, 3))
        out["live"].append(n)
        out["dead"].append(dead)
        out["food"].append(food)
        out["resist"].append(resist)
        fed = food / (food + 0.3)
        crowd = max(0.0, 1.0 - n / cap)
        births = p["division"] * tf * fed * crowd * n
        kill = p["toxin"] * (1.0 - resist) ** 2 * 0.6
        starve = max(0.0, 0.25 - fed) * 0.8
        deaths = (p["death"] + kill + starve) * n
        demand = p["uptake"] * tf * n / cap * 3.0
        supply = p["nutrient"] * (0.4 + p["diffusion"]) * (1.0 - food)
        food = min(1.0, max(0.0, food + (supply - demand * food) * dt))
        if p["toxin"] > 0 and n > 0:
            resist = min(0.95, resist + p["mutation"] * p["toxin"] * (1.0 - resist) * 0.4 * dt)
        n = max(0.0, n + (births - deaths) * dt)
        dead = max(0.0, dead + deaths * dt - 0.15 * dead * dt)
        t += dt
    return out


def describe(p: dict, hours: float = 48.0) -> str:
    r = project(p, hours)
    live = r["live"]
    peak = max(live)
    t_peak = r["t"][live.index(peak)]
    end = live[-1]
    tf = temp_factor(p["temperature"], p["optimum"])
    parts = []
    if end < 1.0:
        gone = next((t for t, v in zip(r["t"], live) if v < 1.0), hours)
        parts.append(f"the colony dies out after about {gone:.0f} hours")
    elif end >= 0.9 * p["max_cells"]:
        hit = next((t for t, v in zip(r["t"], live) if v >= 0.9 * p["max_cells"]), hours)
        parts.append(f"the colony fills the space (about {p['max_cells']} cells) after roughly {hit:.0f} hours")
    elif end < 0.5 * peak:
        parts.append(f"it peaks near {peak:.0f} cells at about {t_peak:.0f} hours, then shrinks to {end:.0f}")
    else:
        parts.append(f"it settles around {end:.0f} cells")
    if tf < 0.3:
        parts.append(f"the temperature {p['temperature']:g} C is far from the optimum {p['optimum']:g} C, "
                     f"so growth is slow")
    if min(r["food"]) < 0.15:
        parts.append("the center runs out of food, expect a dead core")
    if p["toxin"] > 0 and r["resist"][-1] > 0.4:
        parts.append(f"resistance rises to about {100 * r['resist'][-1]:.0f} percent of the population")
    return f"Prediction for {hours:g} hours: " + "; ".join(parts) + "."


def explain_telemetry(tel: dict) -> str:
    if not tel:
        return ""
    bits = [f"After {float(tel.get('hours') or 0):.1f} simulated hours there are {int(tel.get('live') or 0)} "
            f"living and {int(tel.get('dead') or 0)} dead cells"]
    if tel.get("food") is not None:
        bits.append(f"average food {100 * float(tel['food']):.0f} percent")
    if tel.get("resist") is not None and float(tel.get("toxin") or 0) > 0:
        bits.append(f"resistant share {100 * float(tel['resist']):.0f} percent")
    if tel.get("lineages"):
        bits.append(f"{int(tel['lineages'])} lineages")
    if tel.get("paused"):
        bits.append("paused")
    return ", ".join(bits) + "."

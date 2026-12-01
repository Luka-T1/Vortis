from __future__ import annotations

from pathlib import Path
from typing import Optional

from core.inventor import ops

PROMPT = """You are a mechanical engineer measuring a part from a photo so it can be modelled in CAD.
Find the main part (the one in focus, nearest the camera). Estimate its real size in millimetres.
Scale it from objects of known size in the picture: a vernier caliper (jaw about 40 mm long, beam
about 16 mm wide), a pen (about 9 mm thick), a sheet of A4 paper (210 x 297 mm), wood grain,
other copies of the part. Prefer round, standard numbers (whole millimetres, standard drill and
counterbore sizes for metric screws: M4 hole 4.5 counterbore 8, M5 5.5/10, M6 6.6/11, M8 9/15).

Work it out first in "reasoning": name the reference, its size in pixels, the part's sides in
pixels, and the ratio. A channel is cut between two side walls, so the channel is always narrower
than the part: measure the top of one side wall (its thickness) and the gap between the walls.

Describe the part with this JSON and nothing else:
{
 "reasoning": "short measurement notes",
 "kind": "block" or "block_with_channel",
 "length": mm along the channel (or the longest side),
 "width": mm across the channel,
 "height": mm,
 "channel": {"width": mm, "depth": mm from the top of the walls to the lowest point of the floor,
             "wall_thickness": mm of each side wall at its top,
             "floor_sag": mm the floor curves down in the middle (0 for a flat floor)} or null,
 "holes": {"count": n, "spacing": mm between centres along the length, "diameter": mm,
           "cbore_diameter": mm or 0, "cbore_depth": mm or 0, "where": "channel_floor" or "top"} or null,
 "text": {"value": "the engraved or embossed characters", "wall": "front" or "back",
          "height": mm, "depth": mm, "x": mm from the middle of the length (+ is right)} or null,
 "scale_from": "which reference you used",
 "confidence": "high", "medium" or "low",
 "notes": "anything you could not see"
}"""

LIMITS = (5.0, 1000.0)


def _num(value, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def analyze(image: str | Path, timeout_ms: int = 90_000) -> Optional[dict]:
    from google.genai import types

    from core import gemini

    path = Path(image)
    data = path.read_bytes()
    mime = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
    return gemini.as_json([types.Part.from_bytes(data=data, mime_type=mime), PROMPT],
                          tier=gemini.SMART, timeout_ms=timeout_ms)


def _median(values):
    values = sorted(v for v in values if v is not None)
    return values[len(values) // 2] if values else None


def merge(specs: list) -> Optional[dict]:
    specs = [s for s in specs if isinstance(s, dict) and _num(s.get("length")) > 0]
    if not specs:
        return None
    if len(specs) == 1:
        return specs[0]
    sizes = [(_num(s.get("length")), s) for s in specs]
    mid = _median([v for v, _ in sizes])
    keep = [s for v, s in sizes if mid and 0.75 <= v / mid <= 1.33] or specs
    base = dict(min(keep, key=lambda s: abs(_num(s.get("length")) - mid)))
    for k in ("length", "width", "height"):
        base[k] = _median([_num(s.get(k)) for s in keep])
    for group in ("channel", "holes", "text"):
        found = [s[group] for s in keep if isinstance(s.get(group), dict)]
        if len(found) * 2 < len(keep):
            base[group] = None
            continue
        g = dict(found[0])
        for key, value in found[0].items():
            if isinstance(value, (int, float)) and not isinstance(value, bool):
                g[key] = _median([_num(f.get(key)) for f in found if key in f])
        base[group] = g
    base["confidence"] = "high" if len(keep) == len(specs) else "medium"
    return base


def analyze_many(image: str | Path, runs: int = 3) -> Optional[dict]:
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(runs) as pool:
        specs = list(pool.map(lambda _: _safe(image), range(runs)))
    return merge(specs)


def _safe(image):
    try:
        return analyze(image)
    except Exception as e:
        print(f"[Inventor] photo read: {e}")
        return None


def rescale(spec: dict, known: dict) -> dict:
    for k in ("length", "width", "height"):
        real = _num((known or {}).get(k))
        if real > 0 and _num(spec.get(k)) > 0:
            f = real / _num(spec[k])
            break
    else:
        return spec
    out = dict(spec)
    for k in ("length", "width", "height"):
        out[k] = _num(spec.get(k)) * f
    for group, keys in (("channel", ("width", "depth", "floor_sag", "wall_thickness")),
                        ("text", ("height", "x")), ("holes", ("spacing",))):
        if isinstance(spec.get(group), dict):
            g = dict(spec[group])
            for key in keys:
                if key in g:
                    g[key] = _num(g[key]) * f
            out[group] = g
    return out


def validate(spec: dict) -> dict:
    if not isinstance(spec, dict):
        raise ops.ModelError("the picture could not be read as a part")
    lo, hi = LIMITS
    length, width, height = (_num(spec.get(k)) for k in ("length", "width", "height"))
    if not all(lo <= v <= hi for v in (length, width, height)):
        raise ops.ModelError("the estimated size is not plausible")
    out = {"length": round(length), "width": round(width), "height": round(height),
           "channel": None, "holes": None, "text": None,
           "confidence": str(spec.get("confidence") or "low"), "scale_from": str(spec.get("scale_from") or ""),
           "notes": str(spec.get("notes") or "")}
    ch = spec.get("channel") or None
    if isinstance(ch, dict) and _num(ch.get("width")) > 0 and _num(ch.get("depth")) > 0:
        wall = _num(ch.get("wall_thickness"))
        cw = out["width"] - 2 * wall if wall > 0 else _num(ch["width"])
        cw = min(cw, out["width"] - 6)
        cdp = min(_num(ch["depth"]), out["height"] - 4)
        if cw > 2 and cdp > 1:
            out["channel"] = {"width": round(cw, 1), "depth": round(cdp, 1),
                              "floor_sag": round(max(0.0, min(_num(ch.get("floor_sag")), cdp - 1, cw / 2)), 1)}
    floor = out["height"] - (out["channel"]["depth"] if out["channel"] else 0)
    hs = spec.get("holes") or None
    if isinstance(hs, dict) and int(_num(hs.get("count"))) > 0 and _num(hs.get("diameter")) > 0:
        n = max(1, min(int(_num(hs["count"])), 12))
        d = _num(hs["diameter"])
        cb = _num(hs.get("cbore_diameter"))
        cdep = min(_num(hs.get("cbore_depth")), max(0.0, floor - 2))
        if cb <= d:
            cb, cdep = 0.0, 0.0
        room = out["length"] - max(cb, d) - 4
        spacing = 0.0
        if n > 1:
            spacing = min(_num(hs.get("spacing")) or room / (n - 1), room / (n - 1))
        out["holes"] = {"count": n, "diameter": round(d, 1), "cbore_diameter": round(cb, 1),
                        "cbore_depth": round(cdep, 1), "spacing": round(spacing, 1)}
    tx = spec.get("text") or None
    if isinstance(tx, dict) and str(tx.get("value") or "").strip():
        wall = ((out["width"] - out["channel"]["width"]) / 2) if out["channel"] else out["width"]
        h = max(2.0, min(_num(tx.get("height"), 5), wall * 0.8))
        out["text"] = {"value": str(tx["value"]).strip()[:12], "wall": "back" if tx.get("wall") == "back" else "front",
                       "height": round(h, 1), "depth": round(max(0.2, min(_num(tx.get("depth"), 0.5), 2)), 1),
                       "x": round(max(-out["length"] / 2 + h, min(_num(tx.get("x")), out["length"] / 2 - h)), 1)}
    return out


def build(app, spec: dict) -> list[str]:
    done = [ops.new_part(app, "")]
    done.append(ops.extrude(app, "rectangle", {"width": spec["length"], "depth": spec["width"],
                                               "distance": spec["height"]}))
    ch = spec.get("channel")
    if ch:
        done.append(ops.channel(app, ch))
    hs = spec.get("holes")
    if hs:
        n, s = hs["count"], hs["spacing"]
        points = [(-(n - 1) * s / 2 + i * s, 0) for i in range(n)]
        sag = ch.get("floor_sag", 0) if ch else 0
        z = spec["height"] - (ch["depth"] - sag if ch else 0)
        cdep = hs["cbore_depth"] + sag if hs["cbore_depth"] else 0
        done.append(ops.counterbored_holes(app, {"points": points, "diameter": hs["diameter"],
                                                 "cbore_diameter": hs["cbore_diameter"],
                                                 "cbore_depth": cdep, "z": z}))
    tx = spec.get("text")
    if tx:
        wall = ((spec["width"] - ch["width"]) / 2) if ch else spec["width"]
        side = -1 if tx["wall"] == "front" else 1
        y = side * (spec["width"] / 2 - wall / 2) if ch else 0
        done.append(ops.engrave(app, {"text": tx["value"], "height": tx["height"], "depth": tx["depth"],
                                      "x": tx["x"], "y": y}))
    try:
        ops.set_view(app, "iso")
    except Exception:
        pass
    return done


def describe(spec: dict) -> str:
    parts = [f"{spec['length']:g} x {spec['width']:g} x {spec['height']:g} mm block"]
    ch = spec.get("channel")
    if ch:
        parts.append(f"channel {ch['width']:g} wide {ch['depth']:g} deep")
    hs = spec.get("holes")
    if hs:
        bore = f" counterbored {hs['cbore_diameter']:g}" if hs["cbore_diameter"] else ""
        parts.append(f"{hs['count']} holes {hs['diameter']:g} mm{bore}, {hs['spacing']:g} mm apart")
    tx = spec.get("text")
    if tx:
        parts.append(f"'{tx['value']}' engraved")
    return ", ".join(parts)

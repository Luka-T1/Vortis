"""Measure hand tracking on this computer and camera, numbers only.

    python scripts/gesture_check.py

Close Vortis first, it holds the camera. The script says what to do with the
hand for about 40 seconds and writes the summary to
~/.vortis/metrics/gesture_check.json: speed, light, hand size and how steady
and how far apart thumb and index read in each pose. Pictures stay in memory
and are never saved or sent; neither are the landmarks.
"""
from __future__ import annotations

import json
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

OUT = Path.home() / ".vortis" / "metrics" / "gesture_check.json"
SETTLE = 2.0
STEPS = (
    ("open", 5, "Otvorena šaka uspravno prema kameri, miruj"),
    ("pinch", 5, "Spoji palac i kažiprst i drži spojeno, šaka uspravno"),
    ("open_side", 5, "Otvorena šaka okrenuta na stranu (prsti vodoravno), miruj"),
    ("pinch_side", 5, "Spoji palac i kažiprst, šaka i dalje na stranu"),
    ("moving", 6, "Spojeni prsti, polako pomeraj šaku levo-desno"),
    ("two", 5, "Pokaži obe šake"),
)


def summary(rows: list) -> dict:
    """One pose: rows of (interval s, ms, light 0-255, hands, ratio, palm px, side score)."""
    seen = [r for r in rows if r[3]]
    out = {"frames": len(rows), "seen_pct": round(100 * len(seen) / max(1, len(rows))),
           "two_pct": round(100 * sum(r[3] > 1 for r in rows) / max(1, len(rows)))}
    if rows:
        gaps = sorted(r[0] for r in rows)
        ms = sorted(r[1] for r in rows)
        out |= {"fps": round(1 / max(1e-3, statistics.mean(gaps)), 1),
                "longest_gap_ms": round(gaps[-1] * 1000), "read_ms": round(statistics.mean(ms), 1),
                "read_ms_p95": round(ms[int(0.95 * (len(ms) - 1))], 1),
                "light": round(statistics.mean(r[2] for r in rows))}
    if seen:
        ratios = [r[4] for r in seen]
        out |= {"ratio": round(statistics.median(ratios), 3), "ratio_sd": round(statistics.pstdev(ratios), 3),
                "ratio_min": round(min(ratios), 3), "ratio_max": round(max(ratios), 3),
                "palm_px": round(statistics.median(r[5] for r in seen)),
                "side_unsure_pct": round(100 * sum(r[6] < 0.8 for r in seen) / len(seen))}
    return out


def measure(seconds: float, reader, clock: list) -> list:
    import cv2

    from core import webcam
    from core.gesture_service import TARGET_FPS
    from core.pinch import features

    rows, seq, last, end = [], 0, None, time.monotonic() + seconds
    while time.monotonic() < end:
        tick = time.monotonic()
        seq, frame = webcam.latest(seq, 3.0)
        if frame is None:
            raise SystemExit(f"Kamera ne daje sliku: {webcam.error() or 'nepoznat razlog'}. Zatvori Vortis pa probaj ponovo.")
        h, w = frame.shape[:2]
        clock[0] = max(clock[0] + 1, int(tick * 1000))
        began = time.perf_counter()
        res = reader.read(cv2.cvtColor(frame, cv2.COLOR_BGR2RGB), clock[0])
        ms = (time.perf_counter() - began) * 1000
        hands = reader.count(res, w / h)
        ratio = palm = side = 0.0
        if hands:
            f = features([(p.x, p.y, p.z) for p in res.hand_landmarks[0]], 0.6, w / h)
            if f:
                ratio, palm = f.ratio, f.palm * w
            side = res.handedness[0][0].score if res.handedness and res.handedness[0] else 0.0
        if last is not None:
            rows.append((tick - last, ms, float(frame[::8, ::8].mean()), hands, ratio, palm, side))
        last = tick
        time.sleep(max(0.0, 1 / TARGET_FPS - (time.monotonic() - tick)))
    return rows


def main() -> None:
    from core import webcam
    from core.gesture_service import TARGET_FPS, Recogniser

    reader = Recogniser()
    clock = [0]
    out = {"at": time.strftime("%Y-%m-%d %H:%M"), "poses": {}}
    webcam.need("gesture-check", TARGET_FPS)
    try:
        for name, seconds, text in STEPS:
            print(f"\n{text} ({seconds} s)", flush=True)
            measure(SETTLE, reader, clock)
            out["poses"][name] = summary(measure(seconds, reader, clock))
        _, frame = webcam.latest(0, 3.0)
        if frame is not None:
            out["picture"] = [frame.shape[1], frame.shape[0]]
    finally:
        webcam.drop("gesture-check")
        reader.close()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))
    print(f"\nGotovo. Brojevi su u {OUT}")


if __name__ == "__main__":
    main()

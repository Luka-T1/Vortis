"""Live standard part in real Inventor: 50 x 30 x 10 plate, hole d6, four corner fillets, saved.

Every step is measured against Inventor's geometry with a 0.01 mm tolerance. Run it with
the Vortis interpreter:  python scripts/inventor_standard.py
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.inventor import com, kernel, measure
from core.inventor.checks import TOL_MM, compare, flag

REPORT_DIR = Path.home() / ".vortis" / "tests"
PART_DIR = Path.home() / "Documents" / "Vortis" / "Inventor"
_HOOKS: list = []


def on_inventory(fn) -> None:
    """Register a callable(report: dict) run after a successful part; the inventory step plugs in here."""
    _HOOKS.append(fn)


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    i = 2
    while path.with_name(f"{path.stem}-{i}{path.suffix}").exists():
        i += 1
    return path.with_name(f"{path.stem}-{i}{path.suffix}")


def run_standard(app, save_dir: Path = PART_DIR, report_dir: Path = REPORT_DIR) -> dict:
    records: list = []
    t0 = time.time()

    def record(step: str, res: dict) -> bool:
        for c in res["checks"]:
            records.append({"step": f"{step}: {c['step']}", "requested": c["requested"], "measured": c["measured"],
                            "error": c["error"], "ok": c["ok"]})
        if not res["ok"]:
            records.append({"step": step, "requested": None, "measured": None, "error": None, "ok": False,
                            "note": res.get("message")})
        return res["ok"]

    k = kernel.new_part(app, "Vortis standard plate")
    opened = k.doc
    ok = True
    try:
        steps = [
            ("sketch plate", "sketch", {"ops": [
                {"op": "new", "plane": "xy", "name": "plate_sketch"},
                {"op": "rect", "p1": [0, 0], "p2": [50, 30]},
                {"op": "constrain", "kind": "coincident", "a": "l1.start", "b": "origin"},
                {"op": "dimension", "kind": "distance", "a": "l1", "value": 50, "orientation": "horizontal", "name": "plate_w"},
                {"op": "dimension", "kind": "distance", "a": "l2", "value": 30, "orientation": "vertical", "name": "plate_h"},
            ]}),
            ("extrude 10", "feature", {"type": "extrude", "sketch": "plate_sketch", "distance": 10, "name": "plate_body"}),
            ("hole d6", "feature", {"type": "hole", "face": {"side": "top"}, "diameter": 6, "depth": "through", "name": "hole_d6",
                                    "positions": [{"from": [{"from_face": {"side": "left"}, "distance": 10},
                                                            {"from_face": {"side": "front"}, "distance": 10}]}]}),
            ("fillet 2", "feature", {"type": "fillet", "radius": 2, "name": "corner_fillet",
                                     "edges": {"direction": "z", "type": "line", "convex": True}}),
        ]
        for label, action, params in steps:
            res = k.run(action, params)
            ok = record(label, res) and ok
            if not res["ok"]:
                break
            if label == "extrude 10":
                b = measure.body_box(k.cd)
                for nm, want, got in zip(("length", "width", "height"), (50.0, 30.0, 10.0), b["size"]):
                    c = compare(f"overall {nm}", want, got)
                    records.append({"step": f"{label}: {c.step}", "requested": want, "measured": got,
                                    "error": c.error, "ok": c.ok})
                    ok = ok and c.ok
        if ok:
            vm = measure.volume_mass(k.cd)
            want_v = 50 * 30 * 10 - 3.141592653589793 * 3 ** 2 * 10 - (4 - 3.141592653589793) * 2 ** 2 * 10
            c = compare("volume = block - hole - corner fillets", want_v, vm["volume_mm3"], 0.05, "mm3")
            records.append({"step": f"fillet 2: {c.step}", "requested": want_v, "measured": vm["volume_mm3"],
                            "error": c.error, "ok": c.ok})
            ok = ok and c.ok
        saved = ""
        if ok:
            save_dir.mkdir(parents=True, exist_ok=True)
            path = _unique(save_dir / f"standard-plate-{time.strftime('%Y%m%d-%H%M%S')}.ipt")
            opened.SaveAs(str(path), False)
            saved = str(path)
            records.append({"step": "save", "requested": str(path), "measured": opened.FullFileName,
                            "error": None, "ok": Path(opened.FullFileName).exists()})
            ok = ok and Path(opened.FullFileName).exists()
    finally:
        try:
            opened.Close(True)
        except Exception:
            pass
    report = {"name": "inventor_standard", "ok": ok, "tolerance_mm": TOL_MM, "saved": saved,
              "seconds": round(time.time() - t0, 1), "records": records}
    for fn in _HOOKS:
        if ok:
            fn(report)
    return report


def write_reports(report: dict, report_dir: Path = REPORT_DIR) -> tuple[Path, Path]:
    report_dir.mkdir(parents=True, exist_ok=True)
    stem = f"inventor_standard-{time.strftime('%Y%m%d-%H%M%S')}"
    js = _unique(report_dir / f"{stem}.json")
    md = _unique(report_dir / f"{stem}.md")
    js.write_text(json.dumps(report, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    rows = ["| step | requested | measured | error | ok |", "|---|---|---|---|---|"]
    for r in report["records"]:
        err = "" if r["error"] is None else f"{r['error']:.6f}"
        rows.append(f"| {r['step']} | {r['requested']} | {r['measured']} | {err} | {'ok' if r['ok'] else 'FAIL'} |")
    md.write_text(f"# Inventor standard part: {'PASS' if report['ok'] else 'FAIL'}\n\nSaved: {report['saved']}\n\n"
                  + "\n".join(rows) + "\n", encoding="utf-8")
    return js, md


def main() -> int:
    connector = com.CONNECTOR
    app = None
    try:
        app = connector.connect(True, visible=False)
        try:
            app.SilentOperation = True
        except Exception:
            pass
        report = run_standard(app)
    except com.InventorUnavailable as e:
        print(f"Inventor unavailable: {e}")
        return 2
    finally:
        closed = connector.quit_launched()
        if closed:
            print(f"closed Inventor instance(s) started by this run: {closed}")
    js, md = write_reports(report)
    for r in report["records"]:
        err = "-" if r["error"] is None else f"{r['error']:.6f}"
        print(f"{'ok  ' if r['ok'] else 'FAIL'} {r['step']:<58} req={r['requested']} meas={r['measured']} err={err}")
    print(f"{'PASS' if report['ok'] else 'FAIL'}  report {js} / {md}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())

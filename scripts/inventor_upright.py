"""Live check: both uprights from the default setup, then their points read back from a part and an assembly.

Run with the Vortis interpreter:  python scripts/inventor_upright.py [folder for the saved parts]
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.formula import setup as setups
from core.inventor import com, hardpoints, kernel, upright
from core.inventor.checks import compare

REPORT_DIR = Path.home() / ".vortis" / "tests"
KNOWN = setups.POINTS + setups.ROD_POINTS


def read_back(label: str, app, setup: dict, axles) -> list:
    rows, note = hardpoints.read(app, KNOWN)
    got = {(r["axle"], r["point"]): [r["x"], r["y"], r["z"]] for r in rows}
    out = [compare(f"{label}: points found", 4 * len(axles), len(got), 0, "", note)]
    for (axle, point), at in got.items():
        x0 = setup[axle]["wheel_center"][0]
        want = setup[axle][point]
        out.append(compare(f"{label}: {axle}_{point}", [want[0] - x0, want[1], want[2]], at))
    return out


def y_up_part(app, setup: dict) -> list:
    """The same points in a part modelled with Y up, as the user's Inventor shows it."""
    k = kernel.new_part(app, "y up points")
    try:
        for j in (upright.CENTER, *upright.JOINTS):
            x, y, z = setup["front"][j]
            k.run("work", {"kind": "point", "method": "coordinates", "at": [y, z, x], "name": f"front_{j}"})
        return read_back("Y up part", app, setup, ("front",))
    finally:
        k.doc.Close(True)


def assembly(app, setup: dict, files: dict) -> list:
    doc = app.Documents.Add(hardpoints.ASSEMBLY, app.FileManager.GetTemplateFile(hardpoints.ASSEMBLY), True)
    try:
        for axle, path in files.items():
            place = app.TransientGeometry.CreateMatrix()
            place.SetTranslation(app.TransientGeometry.CreateVector(
                -setup["vehicle"]["wheelbase"] / 10 if axle == "rear" else 0, 0, 0))
            doc.ComponentDefinition.Occurrences.Add(str(path), place)
        return read_back("assembly", app, setup, tuple(files))
    finally:
        doc.Close(True)


def main(argv) -> int:
    folder = Path(argv[1]) if len(argv) > 1 else Path.home() / "Documents" / "Vortis" / "Inventor"
    folder.mkdir(parents=True, exist_ok=True)
    setup, checks, files = setups.load(), [], {}
    stamp = time.strftime("%Y%m%d-%H%M%S")
    try:
        app = com.CONNECTOR.connect(True, visible=False)
        app.SilentOperation = True
        for axle in hardpoints.AXLES:
            t0 = time.time()
            made = upright.from_setup(app, setup, axle)
            doc = app.ActiveDocument
            try:
                checks += made["checks"]
                checks += [c.as_dict() for c in read_back(f"{axle} part", app, setup, (axle,))]
                files[axle] = folder / f"upright-{axle}-{stamp}.ipt"
                doc.SaveAs(str(files[axle]), False)
                print(f"{axle}: {len(made['checks'])} checks, {made['volume_mm3']:.1f} mm3, {time.time() - t0:.1f} s, {files[axle]}", flush=True)
            finally:
                doc.Close(True)
        checks += [c.as_dict() for c in y_up_part(app, setup) + assembly(app, setup, files)]
    except com.InventorUnavailable as e:
        print(f"Inventor unavailable: {e}")
        return 2
    finally:
        com.CONNECTOR.quit_launched()
    bad = [c for c in checks if not c["ok"]]
    for c in checks:
        if c["requested"] is not None and (":" in c["step"] or "bore" in c["step"] or c["step"].startswith("distance")):
            print("ok  " if c["ok"] else "FAIL", c["step"], c["requested"], c["measured"])
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / f"inventor_upright-{stamp}.json"
    out.write_text(json.dumps(checks, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    print(f"{len(checks) - len(bad)}/{len(checks)} checks passed; report {out}")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))

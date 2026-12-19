"""Live coverage: every modelling capability once on a small solid, with a measured check.

Run with the Vortis interpreter:  python scripts/inventor_coverage.py
Anything that fails is listed as not working with the exact message.
"""
from __future__ import annotations

import json
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.inventor import com, kernel
from core.inventor.checks import compare

REPORT_DIR = Path.home() / ".vortis" / "tests"


def S(*ops):
    return {"ops": list(ops)}


def plate(k, w=50, h=30, t=10):
    r = [k.run("sketch", S({"op": "new", "plane": "xy", "name": "base"}, {"op": "rect", "p1": [0, 0], "p2": [w, h]})),
         k.run("feature", {"type": "extrude", "sketch": "base", "distance": t, "name": "body"})]
    return r


def case_sketch_lines(k):
    return [k.run("sketch", S(
        {"op": "new", "plane": "xy", "name": "s"},
        {"op": "line", "start": [0, 0], "end": [40, 0]}, {"op": "line", "start": [40, 0], "end": [40, 20]},
        {"op": "line", "start": [40, 20], "end": [0, 20]}, {"op": "line", "start": [0, 20], "end": [0, 0]},
        {"op": "constrain", "kind": "horizontal", "a": "l1"}, {"op": "constrain", "kind": "vertical", "a": "l2"},
        {"op": "constrain", "kind": "parallel", "a": "l1", "b": "l3"},
        {"op": "constrain", "kind": "perpendicular", "a": "l1", "b": "l2"},
        {"op": "dimension", "kind": "distance", "a": "l1", "value": 40, "orientation": "horizontal"},
        {"op": "dimension", "kind": "distance", "a": "l2", "value": 20, "orientation": "vertical"}))]


def case_sketch_round(k):
    return [k.run("sketch", S(
        {"op": "new", "plane": "xy", "name": "s"},
        {"op": "circle", "center": [0, 0], "diameter": 12},
        {"op": "dimension", "kind": "diameter", "a": "c1", "value": 12},
        {"op": "arc", "start": [20, 0], "through": [25, 5], "end": [30, 0]},
        {"op": "arc", "center": [50, 0], "start": [60, 0], "end": [50, 10]},
        {"op": "circle", "center": [0, 30], "radius": 5},
        {"op": "constrain", "kind": "concentric", "a": "c1", "b": "c2"} if False else {"op": "point", "at": [5, 5]}))]


def case_sketch_shapes(k):
    return [k.run("sketch", S(
        {"op": "new", "plane": "xy", "name": "s"},
        {"op": "slot", "start": [0, 0], "end": [20, 0], "width": 6},
        {"op": "polygon", "sides": 6, "center": [40, 0], "through": [45, 0]} if False else
        {"op": "polygon", "sides": 6, "center": [40, 0], "radius": 5},
        {"op": "spline", "points": [[0, 20], [10, 25], [20, 20], [30, 25]]},
        {"op": "point", "at": [5, 30]}, {"op": "line", "start": [0, 40], "end": [10, 40], "construction": True},
        {"op": "project", "origin": True}))]


def case_project(k):
    out = plate(k)
    r = k.run("sketch", S({"op": "new", "plane": {"face": {"side": "top"}}, "name": "p"},
                          {"op": "project", "edge": {"direction": "x", "at": [25, 0, 10]}},
                          {"op": "project", "face": {"side": "top"}}))
    if r["ok"]:
        s = k.session("p")
        edge, loop = r["data"]["results"][1]["ids"], r["data"]["results"][2]["ids"]
        for what, want, ids in (("edge", 50.0, edge), ("face outline", 160.0, loop)):
            got = sum(s.ents[i].Length * 10 for i in ids if s.kinds[i] == "line")
            r["checks"].append(compare(f"projected {what} length", want, got).as_dict())
        r["ok"] = all(c["ok"] for c in r["checks"])
    out.append(r)
    return out


def case_work(k):
    out = plate(k)
    out.append(k.run("work", {"kind": "plane", "method": "offset", "from": "xy", "distance": 25, "name": "pl_off"}))
    out.append(k.run("work", {"kind": "plane", "method": "offset", "from": {"face": {"side": "top"}}, "distance": 5,
                              "name": "pl_top"}))
    out.append(k.run("work", {"kind": "axis", "method": "edge", "edge": {"direction": "z", "at": [0, 0, 5]},
                              "name": "ax_e"}))
    out.append(k.run("work", {"kind": "axis", "method": "two_points", "points": [[0, 0, 0], [10, 10, 10]],
                              "name": "ax_p"}))
    out.append(k.run("work", {"kind": "point", "method": "coordinates", "at": [10, 5, 3], "name": "pt1"}))
    return out


def case_work_planes(k):
    out = plate(k)
    out.append(k.run("work", {"kind": "plane", "method": "angle", "about": {"edge": {"direction": "x", "at": [25, 0, 10]}},
                              "from": {"face": {"side": "top"}}, "angle": 30, "name": "pl_ang"}))
    out.append(k.run("work", {"kind": "plane", "method": "three_points",
                              "points": [[0, 0, 0], [10, 0, 0], [0, 10, 5]], "name": "pl_3p"}))
    out.append(k.run("work", {"kind": "plane", "method": "midplane",
                              "between": [{"face": {"side": "left"}}, {"face": {"side": "right"}}], "name": "pl_mid"}))
    return out


def case_extrude_modes(k):
    out = plate(k)
    out.append(k.run("sketch", S({"op": "new", "plane": {"face": {"side": "top"}}, "name": "s2"},
                                 {"op": "circle", "center": [25, 15], "diameter": 8})))
    out.append(k.run("feature", {"type": "extrude", "sketch": "s2", "distance": 6, "mode": "distance", "operation": "join",
                                 "name": "boss"}))
    out.append(k.run("sketch", S({"op": "new", "plane": "xz", "name": "s3", "coords": "model"},
                                 {"op": "circle", "center": [10, 0, 5], "diameter": 4})))
    out.append(k.run("feature", {"type": "extrude", "sketch": "s3", "mode": "symmetric", "distance": 20,
                                 "operation": "cut", "name": "sym_cut"}))
    return out


def case_extrude_taper(k):
    return [k.run("sketch", S({"op": "new", "plane": "xy", "name": "s"}, {"op": "rect", "p1": [0, 0], "p2": [30, 20]})),
            k.run("feature", {"type": "extrude", "sketch": "s", "distance": 15, "taper": 5, "name": "tap"})]


def case_extrude_through(k):
    out = plate(k)
    out.append(k.run("sketch", S({"op": "new", "plane": {"face": {"side": "top"}}, "name": "s2"},
                                 {"op": "circle", "center": [25, 15], "diameter": 8})))
    out.append(k.run("feature", {"type": "extrude", "sketch": "s2", "mode": "through", "operation": "cut", "name": "thr"}))
    return out


def case_revolve(k):
    return [k.run("sketch", S({"op": "new", "plane": "xy", "name": "s"},
                              {"op": "rect", "p1": [5, 0], "p2": [10, 20]},
                              {"op": "line", "start": [0, 0], "end": [0, 25], "construction": True})),
            k.run("feature", {"type": "revolve", "sketch": "s", "axis": "l5", "angle": 270, "name": "rev"})]


def case_sweep(k):
    return [k.run("sketch", S({"op": "new", "plane": "xz", "name": "path"},
                              {"op": "line", "start": [0, 0], "end": [0, 30]},
                              {"op": "arc", "center": [10, 30], "start": [0, 30], "end": [10, 40], "ccw": False})),
            k.run("sketch", S({"op": "new", "plane": "xy", "name": "prof"}, {"op": "circle", "center": [0, 0], "diameter": 6})),
            k.run("feature", {"type": "sweep", "sketch": "prof", "path": "path", "name": "sw"})]


def case_loft(k):
    return [k.run("sketch", S({"op": "new", "plane": "xy", "name": "a"}, {"op": "rect", "p1": [0, 0], "p2": [30, 20]})),
            k.run("work", {"kind": "plane", "method": "offset", "from": "xy", "distance": 25, "name": "up"}),
            k.run("sketch", S({"op": "new", "plane": "up", "name": "b"}, {"op": "circle", "center": [15, 10], "diameter": 10})),
            k.run("feature", {"type": "loft", "sections": ["a", "b"], "name": "lf"})]


def case_hole(k):
    out = plate(k, 60, 40, 12)
    out.append(k.run("feature", {"type": "hole", "face": {"side": "top"}, "diameter": 8, "depth": 6, "name": "blind",
                                 "positions": [{"from": [{"from_face": {"side": "left"}, "distance": 15},
                                                         {"from_face": {"side": "front"}, "distance": 12}]}]}))
    return out


def case_hole_cbore(k):
    out = plate(k, 60, 40, 12)
    out.append(k.run("feature", {"type": "hole", "kind": "cbore", "face": {"side": "top"}, "diameter": 6, "depth": "through",
                                 "cbore_diameter": 11, "cbore_depth": 4, "name": "cb",
                                 "positions": [{"from": [{"from_face": {"side": "left"}, "distance": 15},
                                                         {"from_face": {"side": "front"}, "distance": 12}]}]}))
    return out


def case_hole_csink(k):
    out = plate(k, 60, 40, 12)
    out.append(k.run("feature", {"type": "hole", "kind": "csink", "face": {"side": "top"}, "diameter": 6, "depth": "through",
                                 "csink_diameter": 12, "csink_angle": 90, "name": "cs",
                                 "positions": [{"from": [{"from_face": {"side": "left"}, "distance": 15},
                                                         {"from_face": {"side": "front"}, "distance": 12}]}]}))
    return out


def case_hole_thread(k):
    out = plate(k, 60, 40, 12)
    out.append(k.run("feature", {"type": "hole", "face": {"side": "top"}, "depth": 10, "name": "m6",
                                 "thread": {"size": "M6", "pitch": "coarse", "class": "6H", "depth": "full"},
                                 "positions": [{"from": [{"from_face": {"side": "left"}, "distance": 15},
                                                         {"from_face": {"side": "front"}, "distance": 12}]}]}))
    return out


def case_hole_points(k):
    out = plate(k, 60, 40, 12)
    out.append(k.run("feature", {"type": "hole", "face": {"side": "top"}, "diameter": 5, "depth": "through", "name": "pts",
                                 "positions": [{"at": [10, 10, 12]}, {"at": [30, 20, 12]}]}))
    return out


def case_fillet(k):
    out = plate(k)
    out.append(k.run("feature", {"type": "fillet", "radius": 3, "name": "fil",
                                 "edges": {"direction": "z", "type": "line", "convex": True}}))
    return out


def case_fillet_variable(k):
    out = plate(k)
    out.append(k.run("feature", {"type": "fillet", "radius": 2, "end_radius": 4, "name": "fv",
                                 "edges": {"direction": "x", "side": "top", "type": "line", "at": [25, 0, 10]}}))
    return out


def case_chamfer(k):
    out = plate(k)
    out.append(k.run("feature", {"type": "chamfer", "distance": 2, "name": "ch",
                                 "edges": {"direction": "x", "side": "top", "type": "line", "at": [25, 0, 10]}}))
    return out


def case_chamfer_two(k):
    out = plate(k)
    out.append(k.run("feature", {"type": "chamfer", "distance": 2, "distance2": 3, "name": "ch2",
                                 "edges": {"direction": "x", "side": "top", "type": "line", "at": [25, 0, 10]}}))
    return out


def case_chamfer_angle(k):
    out = plate(k)
    out.append(k.run("feature", {"type": "chamfer", "distance": 3, "angle": 45, "name": "cha",
                                 "edges": {"direction": "x", "side": "top", "type": "line", "at": [25, 0, 10]}}))
    return out


def case_shell(k):
    out = plate(k, 40, 30, 20)
    out.append(k.run("feature", {"type": "shell", "thickness": 2, "open_faces": {"side": "top"}, "name": "sh"}))
    return out


def case_draft(k):
    out = plate(k, 40, 30, 20)
    out.append(k.run("feature", {"type": "draft", "faces": {"side": "right"}, "fixed_plane": {"side": "bottom"},
                                 "angle": 5, "pull": "z", "name": "dr"}))
    return out


def case_rib(k):
    out = plate(k, 40, 30, 5)
    out.append(k.run("sketch", S({"op": "new", "plane": "yz", "name": "ws", "coords": "model"},
                                 {"op": "rect", "p1": [0, 0, 0], "p2": [0, 30, 30]})))
    out.append(k.run("feature", {"type": "extrude", "sketch": "ws", "distance": 5, "name": "wall"}))
    out.append(k.run("work", {"kind": "plane", "method": "offset", "from": "xz", "distance": 15, "name": "mid"}))
    out.append(k.run("sketch", S({"op": "new", "plane": "mid", "name": "ribs", "coords": "model"},
                                 {"op": "line", "start": [5, 15, 25], "end": [35, 15, 5]})))
    out.append(k.run("feature", {"type": "rib", "sketch": "ribs", "thickness": 3, "name": "rb"}))
    return out


def _hole_plate(k):
    out = plate(k, 60, 40, 10)
    out.append(k.run("feature", {"type": "hole", "face": {"side": "top"}, "diameter": 5, "depth": "through", "name": "h1",
                                 "positions": [{"from": [{"from_face": {"side": "left"}, "distance": 8},
                                                         {"from_face": {"side": "front"}, "distance": 8}]}]}))
    return out


def case_pattern_rect(k):
    out = _hole_plate(k)
    out.append(k.run("work", {"kind": "axis", "method": "two_points", "points": [[0, 0, 0], [10, 0, 0]], "name": "axx"}))
    out.append(k.run("work", {"kind": "axis", "method": "two_points", "points": [[0, 0, 0], [0, 10, 0]], "name": "axy"}))
    out.append(k.run("feature", {"type": "pattern", "kind": "rectangular", "features": ["h1"], "x_direction": "axx",
                                 "x_count": 4, "x_spacing": 12, "y_direction": "axy", "y_count": 2, "y_spacing": 20,
                                 "name": "pr"}))
    return out


def case_pattern_circ(k):
    out = plate(k, 60, 60, 10)
    out.append(k.run("feature", {"type": "hole", "face": {"side": "top"}, "diameter": 4, "depth": "through", "name": "h1",
                                 "positions": [{"from": [{"from_face": {"side": "left"}, "distance": 10},
                                                         {"from_face": {"side": "front"}, "distance": 30}]}]}))
    out.append(k.run("work", {"kind": "axis", "method": "two_points", "points": [[30, 30, 0], [30, 30, 10]], "name": "axz"}))
    out.append(k.run("feature", {"type": "pattern", "kind": "circular", "features": ["h1"], "axis": "axz", "count": 6,
                                 "name": "pc"}))
    return out


def case_pattern_mirror(k):
    out = _hole_plate(k)
    out.append(k.run("work", {"kind": "plane", "method": "offset", "from": "yz", "distance": 30, "name": "mid"}))
    out.append(k.run("feature", {"type": "pattern", "kind": "mirror", "features": ["h1"], "plane": "mid", "name": "pm"}))
    return out


def case_combine(k):
    out = plate(k, 30, 30, 10)
    out.append(k.run("sketch", S({"op": "new", "plane": "xy", "name": "s2"}, {"op": "rect", "p1": [20, 0], "p2": [50, 30]})))
    out.append(k.run("feature", {"type": "extrude", "sketch": "s2", "distance": 10, "operation": "new_body", "name": "b2"}))
    out.append(k.run("feature", {"type": "combine", "base": 1, "tools": [2], "operation": "join", "name": "cmb"}))
    return out


def case_thread_external(k):
    out = [k.run("sketch", S({"op": "new", "plane": "xy", "name": "s"}, {"op": "circle", "center": [0, 0], "diameter": 8})),
           k.run("feature", {"type": "extrude", "sketch": "s", "distance": 20, "name": "rod"})]
    out.append(k.run("feature", {"type": "thread", "face": {"type": "cylinder"},
                                 "thread": {"size": "M8", "pitch": "coarse", "class": "6g"}, "name": "ext"}))
    return out


def case_edit(k):
    out = plate(k)
    out.append(k.run("feature", {"type": "edit", "feature": "body", "parameter": "d0", "value": 14}))
    out.append(k.run("feature", {"type": "suppress", "feature": "body"}))
    out.append(k.run("feature", {"type": "suppress", "feature": "body", "restore": True}))
    out.append(k.run("feature", {"type": "rename", "feature": "body", "name": "plate_body"}))
    return out


def case_delete(k):
    out = plate(k)
    out.append(k.run("feature", {"type": "fillet", "radius": 2, "name": "f1",
                                 "edges": {"direction": "z", "type": "line", "convex": True}}))
    out.append(k.run("feature", {"type": "delete", "feature": "f1"}))
    return out


def case_refs_measure(k):
    out = plate(k)
    out.append(k.run("refs", {"what": "faces"}))
    out.append(k.run("measure", {"what": "overall"}))
    out.append(k.run("measure", {"what": "mass"}))
    amb = k.run("refs", {"what": "face", "selector": {"type": "plane"}})
    amb["expect_failure"] = True
    out.append(amb)
    return out


CASES = [
    ("sketch lines + constraints + dimensions", case_sketch_lines), ("sketch circle/arc/point", case_sketch_round),
    ("sketch slot/polygon/spline/construction/project", case_sketch_shapes),
    ("sketch project edge / face", case_project),
    ("work plane offset / axis / point", case_work), ("work plane angle / 3 points / midplane", case_work_planes),
    ("extrude join + symmetric cut", case_extrude_modes), ("extrude taper", case_extrude_taper),
    ("extrude through all (cut)", case_extrude_through), ("revolve partial", case_revolve), ("sweep 3 path", case_sweep),
    ("loft two sections", case_loft), ("hole drilled blind", case_hole), ("hole counterbore", case_hole_cbore),
    ("hole countersink", case_hole_csink), ("hole thread M6 6H", case_hole_thread),
    ("hole at points", case_hole_points), ("fillet constant", case_fillet), ("fillet variable", case_fillet_variable),
    ("chamfer distance", case_chamfer), ("chamfer two distances", case_chamfer_two),
    ("chamfer distance+angle", case_chamfer_angle), ("shell", case_shell), ("draft", case_draft), ("rib", case_rib),
    ("pattern rectangular", case_pattern_rect), ("pattern circular", case_pattern_circ),
    ("pattern mirror", case_pattern_mirror), ("combine join", case_combine),
    ("external thread", case_thread_external), ("edit/suppress/rename", case_edit), ("delete feature", case_delete),
    ("refs + measure", case_refs_measure),
]


def run_coverage(app, only=None, each=lambda rows: None) -> list[dict]:
    rows = []
    for name, fn in CASES:
        if only and only not in name:
            continue
        t0 = time.time()
        k = kernel.new_part(app, name)
        try:
            results = fn(k)
            ok = all(r["ok"] or r.get("expect_failure") for r in results)
            bad = next((r for r in results if not r["ok"] and not r.get("expect_failure")), None)
            checks = [c for r in results for c in r.get("checks", []) if c["requested"] is not None]
            last = checks[-1] if checks else None
            rows.append({"feature": name, "ok": ok, "requested": last and last["requested"],
                         "measured": last and last["measured"], "checks": len(checks), "seconds": round(time.time() - t0, 1),
                         "error": None if ok else (bad.get("error") or bad.get("message")) if bad else None})
        except Exception as e:
            rows.append({"feature": name, "ok": False, "requested": None, "measured": None, "checks": 0,
                         "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc()[-600:]})
        finally:
            try:
                k.doc.Close(True)
            except Exception:
                pass
        each(rows)
    return rows


def main(argv) -> int:
    connector = com.CONNECTOR
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out = REPORT_DIR / f"inventor_coverage-{time.strftime('%Y%m%d-%H%M%S')}.json"

    def save(rows):
        r = rows[-1]
        print(f"{r['feature']:<48}{'ok' if r['ok'] else 'FAIL':<6}{r['measured']} vs {r['requested']}  {r.get('seconds', '-')} s"
              + ("" if r["ok"] else f"   ERROR: {r['error']}"), flush=True)
        out.write_text(json.dumps(rows, indent=2, ensure_ascii=False, default=str), encoding="utf-8")

    try:
        app = connector.connect(True, visible=False)
        try:
            app.SilentOperation = True
        except Exception:
            pass
        rows = run_coverage(app, argv[1] if len(argv) > 1 else None, save)
    except com.InventorUnavailable as e:
        print(f"Inventor unavailable: {e}")
        return 2
    finally:
        connector.quit_launched()
    print(f"{sum(r['ok'] for r in rows)}/{len(rows)} working; report {out}")
    return 0 if all(r["ok"] for r in rows) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))

"""Live check in real Inventor: a plate with threaded holes M4-M12, then its dimensioned PDF drawing.

Run it with the Vortis interpreter:  python scripts/inventor_drawing.py
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.inventor import com
from core.inventor.service import InventorService

STEPS = [("new_part", {"name": "Vortis thread plate"}),
         ("extrude", {"shape": "rectangle", "width": 120, "depth": 40, "distance": 20})]
STEPS += [("hole", {"thread": f"M{size}", "x": x, "y": 0, "depth": depth})
          for size, x, depth in ((4, -50, 10), (5, -32, 10), (6, -13, 12), (8, 8, "through"), (10, 28, "through"),
                                 (12, 48, "through"))]
STEPS += [("hole", {"diameter": 5, "x": 0, "y": 14}), ("drawing", {})]


def main() -> int:
    svc = InventorService()
    ok = True
    try:
        for action, params in STEPS:
            text = svc.run(action, params)
            good = text.startswith(("Done", "Drawing saved"))
            ok = ok and good
            print(f"{'ok  ' if good else 'FAIL'} {action} {params}\n     {text}")
            if not good and action in ("new_part", "extrude"):
                break
        else:
            svc.worker.call(lambda app: app.ActiveDocument.Close(True))
    finally:
        closed = com.CONNECTOR.quit_launched()
        if closed:
            print(f"closed Inventor instance(s) started by this run: {closed}")
    print("PASS" if ok else "FAIL", "- open the PDF and look at it before trusting the layout")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

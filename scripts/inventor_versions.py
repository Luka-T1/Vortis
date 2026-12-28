"""Live check in real Inventor: versions of a part, saved and not saved yet, in a temporary folder.

Run it with the Vortis interpreter:  python scripts/inventor_versions.py
"""
from __future__ import annotations

import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.inventor import com
from core.inventor.service import InventorService
from core.inventor.versions import Versions

BOX = ("extrude", {"shape": "rectangle", "width": 60, "depth": 40, "distance": 20}, "60 × 40 × 20")
CYCLE = [
    ("version_save", {"name": "before the hole"}, "version 1"),
    ("hole", {"diameter": 8}, "Done"),
    ("version_compare", {"version": 1}, "features added"),
    ("version_restore", {"version": 1}, "back at version 1"),
    ("version_compare", {"version": 1}, "no difference"),
    ("version_restore", {"version": 2}, "back at version 2"),
    ("versions", {}, "versions: 3"),
]


def main() -> int:
    svc, ok = InventorService(), True
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        svc._versions = Versions(Path(tmp) / "Versions")
        saved = [("save", {"path": str(Path(tmp) / "Vortis versions.ipt")}, "Saved")]
        try:
            for title, first in (("part not saved yet", []), ("saved part", saved)):
                print(f"== {title}")
                for action, params, want in [("new_part", {}, "Done"), BOX, *first, *CYCLE]:
                    text = svc.run(action, params)
                    good = want in text and "WARNING" not in text
                    ok = ok and good
                    print(f"{'ok  ' if good else 'FAIL'} {action} {params}\n     {text}")
                    if not good and action in ("new_part", "extrude", "save"):
                        return 1
                svc.worker.call(lambda app: app.ActiveDocument.Close(True))
        finally:
            closed = com.CONNECTOR.quit_launched()
            if closed:
                print(f"closed Inventor instance(s) started by this run: {closed}")
    print("PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

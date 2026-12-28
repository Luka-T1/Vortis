"""Remembers which Inventor parts are F1 parts and checks them again after every change."""
from __future__ import annotations

import json
import time
from pathlib import Path

from core.inventor import f1_rules
from core.inventor.enums import PART_DOCUMENT
from core.inventor.ops import ModelError

FILE = Path.home() / ".vortis" / "inventor" / "f1_parts.json"
POLL = 3.0


class F1Watch:
    def __init__(self, path: Path | None = None, clock=time.monotonic):
        self.path = Path(path or FILE)
        self._clock = clock
        self._next = 0.0
        self._moving = None
        self.parts = self._load()

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return {k: v for k, v in data.items() if isinstance(v, dict) and v.get("kind") in f1_rules.KINDS} \
            if isinstance(data, dict) else {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".part")
        tmp.write_text(json.dumps(self.parts, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    @staticmethod
    def _doc(app):
        doc = app.ActiveDocument
        return doc if doc is not None and doc.DocumentType == PART_DOCUMENT else None

    @staticmethod
    def _stamp(doc) -> str:
        """Changes with the geometry and with the material."""
        return f"{doc.ComponentDefinition.ModelGeometryVersion}|{f1_rules.material_name(doc)}"

    def _run(self, app, doc, row: dict) -> tuple[list, bool]:
        """(findings, whether the set of broken rules differs from the last check)."""
        found = f1_rules.check(app, row["kind"], row)
        broken = sorted(f"{f.article} {f.what}" for f in found if f.status == f1_rules.FAIL)
        changed = broken != row.get("broken", [])
        row.update(broken=broken, stamp=self._stamp(doc))
        self._save()
        return found, changed

    def command(self, app, p: dict) -> str:
        """Voice: say what F1 part this is, then check it; 'none' stops the checks."""
        doc = self._doc(app)
        if doc is None:
            raise ModelError("no open part (.ipt)")
        key, kind = str(doc.InternalName), str(p.get("part") or "").strip().lower()
        if kind == "none":
            if self.parts.pop(key, None):
                self._save()
            return "This part is no longer checked against the F1 rules."
        row = dict(self.parts.get(key) or {})
        if kind:
            if kind not in f1_rules.KINDS:
                raise ModelError(f"F1 part '{kind}' is not known; use {', '.join(f1_rules.KINDS)}")
            row["kind"] = kind
        if not row.get("kind"):
            raise ModelError(f"say which F1 part this is: {', '.join(f1_rules.KINDS.values())}")
        if p.get("rim_offset") is not None:
            try:
                row["rim_offset"] = float(str(p["rim_offset"]).lower().replace("mm", "").replace(",", ".").strip())
            except ValueError:
                raise ModelError("rim_offset must be a number in mm") from None
        self.parts[key] = row
        found, _ = self._run(app, doc, row)
        return f1_rules.describe(row["kind"], found) + " It will be checked again after every change."

    def carry(self, old: str, new: str) -> None:
        """The same part continues in a document with another id."""
        if old != new and old in self.parts:
            self.parts[new] = dict(self.parts[old])
            self._save()

    def after_step(self, app) -> str:
        """Short result after a step Vortis made itself; empty for a part that is not an F1 part."""
        if not self.parts:
            return ""
        try:
            doc = self._doc(app)
            row = self.parts.get(str(doc.InternalName)) if doc is not None else None
            if row is None or row.get("stamp") == self._stamp(doc):
                return ""
            found, _ = self._run(app, doc, row)
            return " " + f1_rules.describe(row["kind"], found, full=False)
        except Exception as e:
            return f" The F1 rules were NOT checked after this step: {e}."

    def poll(self, app):
        """(short text, whether to say it aloud) once a change made by hand has settled, else None."""
        now = self._clock()
        if not self.parts or now < self._next:
            return None
        self._next = now + POLL
        doc = self._doc(app)
        row = self.parts.get(str(doc.InternalName)) if doc is not None else None
        if row is None:
            return None
        stamp = self._stamp(doc)
        if stamp == row.get("stamp"):
            self._moving = None
            return None
        if stamp != self._moving:
            self._moving = stamp
            return None
        self._moving = None
        try:
            found, changed = self._run(app, doc, row)
        except Exception as e:
            row["stamp"] = stamp
            return f"F1 rules, {f1_rules.KINDS[row['kind']]}: NOT checked after the change: {e}.", True
        return f1_rules.describe(row["kind"], found, full=False), changed

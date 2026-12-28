"""Versions of an Inventor part: keep a copy, list the copies, compare them, go back to one.

Every version is a full .ipt copy beside an index.json with what was measured when it was
saved, so listing and comparing never open a file. Going back first keeps the current state
as a version of its own, so it can always be reversed.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Optional

from core.inventor import ops
from core.inventor.ops import ModelError

LAST = ("", "last", "latest", "poslednja", "poslednju", "zadnja", "zadnju")
CURRENT = ("current", "now", "trenutna", "trenutno", "sada")
SHOWN = 8


@contextmanager
def _silent(app):
    """No Inventor dialog may wait for a click nobody sees."""
    before = app.SilentOperation
    app.SilentOperation = True
    try:
        yield
    finally:
        app.SilentOperation = before


def _same_path(a: str, b: str) -> bool:
    return bool(a and b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def _title(doc) -> str:
    return re.sub(r"\.ipt$", "", str(doc.DisplayName), flags=re.I)


def measure(app) -> dict:
    """What a version is compared by; a part that cannot be read raises instead of saving blanks."""
    doc, cd = ops.part(app)
    info = ops.summary(app)
    out = {k: info[k] for k in ("size_mm", "volume_cm3", "mass_kg") if k in info}
    out["features"] = [str(cd.Features.Item(i).Name) for i in range(1, cd.Features.Count + 1)]
    out["params"] = {str(n): str(e) for n, e in ops.list_parameters(app)}
    try:
        out["material"] = str(doc.ActiveMaterial.DisplayName)
    except Exception:
        pass
    return out


class History:
    """The versions of one part, in one folder."""

    def __init__(self, folder: Path, data: dict):
        self.folder, self.data = folder, data

    @property
    def rows(self) -> list[dict]:
        return self.data["versions"]

    def write(self) -> None:
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = self.folder / "index.part"
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.folder / "index.json")

    def next_number(self) -> int:
        """Past every number in the index and on disk, so no kept file is ever overwritten."""
        used = [r["n"] for r in self.rows]
        used += [int(m[1]) for f in self.folder.glob("v*.ipt") if (m := re.match(r"v(\d+)$", f.stem))]
        return max(used, default=0) + 1

    def add(self, n: int, label: str, stats: Optional[dict], auto: bool) -> dict:
        row = {"n": n, "file": f"v{n:03d}.ipt", "time": time.strftime("%Y-%m-%d %H:%M"),
               "label": label, "auto": auto, "stats": stats}
        self.rows.append(row)
        self.write()
        return row

    def find(self, ref: Any) -> dict:
        """A version by number, by its name, or the last one the user saved."""
        if not self.rows:
            raise ModelError("this part has no saved versions yet")
        text = str(ref if ref is not None else "").strip().lower()
        if text in LAST:
            return ([r for r in self.rows if not r["auto"]] or self.rows)[-1]
        m = re.fullmatch(r"(?:version |verzija |verziju |v)?(\d+)(?:\.0+)?\.?", text)
        hit = [r for r in self.rows if m and r["n"] == int(m[1])]
        if hit:
            return hit[0]
        named = [r for r in self.rows if r["label"].lower() == text]
        if named:
            return named[-1]
        known = ", ".join(_name(r) for r in self.rows[-SHOWN:])
        raise ModelError(f"there is no version '{ref}'; there are {known}")


class Versions:
    def __init__(self, root: Path):
        self.root = Path(root)

    def _all(self) -> list[History]:
        out = []
        for index in sorted(self.root.glob("*/index.json")):
            try:
                data = json.loads(index.read_text(encoding="utf-8"))
                if isinstance(data["versions"], list) and isinstance(data["ids"], list):
                    out.append(History(index.parent, data))
            except (OSError, ValueError, KeyError, TypeError) as e:
                print(f"[Inventor] versions index {index} cannot be read: {e}")
        return out

    def of(self, doc) -> History:
        """The part's history. A file is known by its path; a part not saved yet, or a file that was
        renamed or moved, by Inventor's internal id. A copy made with Save As has the same id, so it
        starts its own history while the original file still exists."""
        path, ident = str(doc.FullFileName or ""), str(doc.InternalName)
        known = self._all()
        for h in known:
            if _same_path(h.data.get("path", ""), path):
                return h
        for h in reversed(known):
            old = h.data.get("path", "")
            if ident in h.data["ids"] and (not old or (path and not Path(old).exists())):
                h.data["path"] = path
                return h
        name = re.sub(r"[^\w\-]+", "_", _title(doc)).strip("_")[:40] or "part"
        base = f"{name}-{re.sub(r'[^0-9A-Za-z]', '', ident)[:8]}"
        folder, k = self.root / base, 2
        while folder.exists():
            folder, k = self.root / f"{base}-{k}", k + 1
        return History(folder, {"name": _title(doc), "path": path, "ids": [ident], "versions": []})

    def _keep(self, app, h: History, label: str, auto: bool = False) -> dict:
        doc, _ = ops.part(app)
        stats = measure(app)
        n = h.next_number()
        h.folder.mkdir(parents=True, exist_ok=True)
        target = h.folder / f"v{n:03d}.ipt"
        with _silent(app):
            doc.SaveAs(str(target), True)
        if not target.is_file() or not target.stat().st_size:
            raise ModelError("Inventor did not write the version file; save the part once and try again")
        return h.add(n, label, stats, auto)

    def save(self, app, p: dict) -> str:
        doc, _ = ops.part(app)
        row = self._keep(app, self.of(doc), str(p.get("name") or "").strip())
        return f"Saved {_name(row)} of {_title(doc)}: {_measures(row['stats'])}."

    def list(self, app) -> str:
        doc, _ = ops.part(app)
        rows = self.of(doc).rows
        if not rows:
            return f"{_title(doc)} has no saved versions yet."
        lines = [f"{_name(r)}, {r['time']}, {_measures(r['stats'])}" for r in reversed(rows[-SHOWN:])]
        older = f"\n- and {len(rows) - SHOWN} older" if len(rows) > SHOWN else ""
        return f"{_title(doc)}, versions: {len(rows)}\n- " + "\n- ".join(lines) + older

    def compare(self, app, p: dict) -> str:
        """Version against version, or against the open part when the second one is not said."""
        doc, _ = ops.part(app)
        h = self.of(doc)
        a = h.find(p.get("version"))
        other = str(p.get("with_version") or "").strip().lower()
        if not other or other in CURRENT:
            name, stats = "the part as it is now", measure(app)
        else:
            b = h.find(other)
            name, stats = _name(b), b["stats"]
        if a["stats"] is None or stats is None:
            raise ModelError("one of these versions is a copy of the file on disk and was never measured")
        found = differences(a["stats"], stats)
        head = f"From {_name(a)} to {name}:"
        if not found:
            return head + " no difference in size, volume, mass, material, features or parameters."
        return head + "\n- " + "\n- ".join(found)

    def restore(self, app, p: dict) -> str:
        """Put a version in place of the open part. The caller must forget objects of the old document."""
        doc, _ = ops.part(app)
        h = self.of(doc)
        row = h.find(p.get("version"))
        source = h.folder / row["file"]
        if not source.is_file():
            raise ModelError(f"the file of {_name(row)} is missing: {source}")
        path = str(doc.FullFileName or "")
        if doc.ReferencingDocuments.Count:
            raise ModelError("the part is used by an open assembly or drawing; close that first")
        backup = self._keep(app, h, f"before going back to version {row['n']}", auto=True)
        if path:
            if doc.Dirty and Path(path).is_file():
                n = h.next_number()
                shutil.copyfile(path, h.folder / f"v{n:03d}.ipt")
                h.add(n, f"file on disk before going back to version {row['n']}", None, auto=True)
            self._replace_file(app, doc, source, path)
        else:
            app.Documents.Add(ops.PART_DOCUMENT, str(source), True)
            ident = str(app.ActiveDocument.InternalName)
            if ident not in h.data["ids"]:
                h.data["ids"].append(ident)
                h.write()
            doc.Close(True)
        text = (f"{h.data['name']} is back at {_name(row)}. "
                f"The state before that is version {backup['n']}")
        now = measure(app)
        text += f". Check: {_measures(now)}"
        off = differences(row["stats"], now) if row["stats"] else []
        if off:
            text += ". WARNING, not the same as when it was saved: " + "; ".join(off)
        return text + "."

    @staticmethod
    def _replace_file(app, doc, source: Path, path: str) -> None:
        tmp = Path(path + ".vortis")
        try:
            shutil.copyfile(source, tmp)
        except OSError as e:
            tmp.unlink(missing_ok=True)
            raise ModelError(f"cannot write next to the part: {e}") from e
        doc.Close(True)
        try:
            os.replace(tmp, path)
        except OSError as e:
            tmp.unlink(missing_ok=True)
            app.Documents.Open(path, True)
            raise ModelError(f"the part file could not be replaced ({e}); it is open again as last saved on "
                             "disk, and unsaved changes are in the newest version") from e
        app.Documents.Open(path, True)


def _name(row: dict) -> str:
    return f"version {row['n']}" + (f" ({row['label']})" if row["label"] else "")


def _measures(stats: Optional[dict]) -> str:
    if stats is None:
        return "not measured"
    return ops.describe(dict(stats, features=len(stats["features"])))


def _some(items: list[str]) -> str:
    more = f" and {len(items) - SHOWN} more" if len(items) > SHOWN else ""
    return ", ".join(items[:SHOWN]) + more


def differences(a: dict, b: dict) -> list[str]:
    out = []
    sa, sb = a.get("size_mm"), b.get("size_mm")
    if sa != sb:
        text = [" × ".join(f"{v:g}" for v in s) + " mm" if s else "no body" for s in (sa, sb)]
        out.append(f"size {text[0]} -> {text[1]}")
    for key, name, unit in (("volume_cm3", "volume", "cm³"), ("mass_kg", "mass", "kg")):
        x, y = a.get(key), b.get(key)
        if x is None or y is None or x == y:
            continue
        share = f" ({(y - x) / x * 100:+.1f}%)" if x else ""
        out.append(f"{name} {x:g} -> {y:g} {unit}{share}")
    if a.get("material") != b.get("material"):
        out.append(f"material {a.get('material') or 'unknown'} -> {b.get('material') or 'unknown'}")
    for word, xs, ys in (("added", b, a), ("removed", a, b)):
        names = [f for f in xs["features"] if f not in ys["features"]]
        if names:
            out.append(f"features {word}: {_some(names)}")
    pa, pb = a["params"], b["params"]
    changed = [f"{n} {pa[n]} -> {pb[n]}" for n in pa if n in pb and pa[n] != pb[n]]
    if changed:
        out.append(f"parameters changed: {_some(changed)}")
    for word, xs, ys in (("added", pb, pa), ("removed", pa, pb)):
        names = [f"{n} = {xs[n]}" for n in xs if n not in ys]
        if names:
            out.append(f"parameters {word}: {_some(names)}")
    return out

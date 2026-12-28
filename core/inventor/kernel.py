"""Modelling kernel: explicit numeric commands with measured read-back.

One Kernel serves one open part. run(action, params) never raises for a
modelling problem: it returns {"ok", "message", "data", "checks"}, where
every check compares a requested number with the one measured from
Inventor's geometry. A failed check or an unhealthy feature rolls the
step back.
"""
from __future__ import annotations

import time
from typing import Any, Callable, Optional

from core.inventor import enums, features, measure, refs, sketches, sketches_api, work
from core.inventor.checks import CheckFailed, Report
from core.inventor.ops import ModelError, Transaction, has_body

_KERNELS: dict = {}


def for_app(app) -> "Kernel":
    """The kernel of the active part document; created on first use."""
    doc = app.ActiveDocument
    if doc is None or doc.DocumentType != enums.PART_DOCUMENT:
        raise ModelError("no open part (.ipt); say 'new part'")
    key = doc.InternalName
    k = _KERNELS.get(key)
    if k is None or k.app is not app:
        k = Kernel(app, doc)
        _KERNELS[key] = k
    return k


def forget() -> None:
    """Drop every kernel, for when a document was closed and opened again under the same id."""
    _KERNELS.clear()


def new_part(app, name: str = ""):
    from core.inventor import ops

    ops.new_part(app, name)
    return for_app(app)


class Kernel:
    def __init__(self, app, doc=None):
        self.app = app
        self.doc = doc or app.ActiveDocument
        self.cd = self.doc.ComponentDefinition
        self.tg = app.TransientGeometry
        self.sketches: dict[str, sketches.SketchSession] = {}
        self.current: Optional[str] = None
        self.work: dict[str, Any] = {}
        self.log: list[dict] = []

    def topo(self) -> refs.Topology:
        return refs.Topology(self.cd, self.tg)

    def session(self, name: Optional[str] = None) -> sketches.SketchSession:
        key = name or self.current
        if not key or key not in self.sketches:
            raise ModelError("no sketch is open; start one with sketch op=new")
        s = self.sketches[key]
        try:
            _ = s.sk.Name
        except Exception:
            self.sketches.pop(key, None)
            raise ModelError(f"sketch {key} no longer exists")
        return s

    def prune(self) -> None:
        for key in list(self.sketches):
            try:
                _ = self.sketches[key].sk.Name
            except Exception:
                self.sketches.pop(key, None)
                if self.current == key:
                    self.current = None
        for key in list(self.work):
            try:
                _ = self.work[key].Name
            except Exception:
                self.work.pop(key, None)

    def feature(self, name: str):
        feats = self.cd.Features
        for i in range(1, feats.Count + 1):
            f = feats.Item(i)
            if f.Name == name:
                return f
        raise ModelError(f"feature '{name}' does not exist; features: {', '.join(self.feature_names()) or 'none'}")

    def feature_names(self) -> list[str]:
        return [self.cd.Features.Item(i).Name for i in range(1, self.cd.Features.Count + 1)]

    def step(self, name: str, fn: Callable[[Report], Any]) -> tuple[Any, Report]:
        """Run fn inside one undo step; any failed check rolls the whole step back."""
        rep = Report()
        before = self.cd.Features.Count
        tr = Transaction(self.app, self.doc, name)
        tr.__enter__()
        try:
            out = fn(rep)
            rep.require()
        except BaseException as e:
            tr.__exit__(type(e), e, None)
            if tr.tx is None and self.cd.Features.Count > before:
                try:
                    self.app.TransactionManager.UndoTransaction()
                except Exception:
                    pass
            self.prune()
            raise
        tr.__exit__(None, None, None)
        return out, rep

    def run(self, action: str, p: Optional[dict] = None) -> dict:
        p = dict(p or {})
        t0 = time.monotonic()
        checks: list = []
        try:
            handler = self._handlers().get(action)
            if handler is None:
                raise ModelError(f"unknown action '{action}'; use {', '.join(sorted(self._handlers()))}")
            data, rep = handler(p)
            checks = rep.as_list() if rep else []
            res = {"ok": True, "action": action, "message": _message(action, data, rep), "data": data,
                   "checks": checks}
        except CheckFailed as e:
            res = {"ok": False, "action": action, "error": "check failed, step rolled back",
                   "message": "Not done and undone: " + str(e), "data": {},
                   "checks": [c.as_dict() for c in e.checks]}
        except Exception as e:
            if not isinstance(e, ModelError):
                if type(e).__name__ != "com_error":
                    raise
                e = ModelError(f"Inventor refused the command: {sketches._com_text(e)}")
            res = {"ok": False, "action": action, "error": str(e), "message": f"Not done: {e}", "data": {},
                   "checks": checks, "candidates": getattr(e, "candidates", None)}
        res["seconds"] = round(time.monotonic() - t0, 3)
        self.log.append({"action": action, "ok": res["ok"], "message": res["message"]})
        return res

    def _handlers(self) -> dict:
        return {
            "sketch": lambda p: sketches_api.run(self, p),
            "feature": lambda p: features.run(self, p),
            "work": lambda p: work.run(self, p),
            "refs": lambda p: _refs(self, p),
            "measure": lambda p: _measure(self, p),
        }



def _message(action: str, data: dict, rep: Optional[Report]) -> str:
    base = str(data.get("summary") or action)
    if rep and rep.checks:
        bad = rep.failed()
        base += " | " + ("; ".join(c.text() for c in bad) if bad else f"{len(rep.checks)} checks ok")
    return base


def _refs(k: Kernel, p: dict):
    topo = k.topo()
    what = str(p.get("what") or "faces").lower()
    if what == "faces":
        spec = p.get("select")
        faces = refs.select_faces(topo, spec, many=True) if spec else topo.faces
        return {"summary": f"{len(faces)} faces", "faces": [f.summary() for f in faces]}, None
    if what == "edges":
        spec = p.get("select")
        edges = refs.select_edges(topo, spec, many=True) if spec else topo.edges
        return {"summary": f"{len(edges)} edges", "edges": [e.summary() for e in edges]}, None
    raise ModelError("refs 'what' must be faces or edges")


def _measure(k: Kernel, p: dict):
    from core.inventor import measure_api

    return measure_api.run(k, p), None

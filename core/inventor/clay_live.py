"""Inventor following the modelling desk while the hands work.

Two pictures of the same bodies in one part document:
* while a hand holds a body, its triangles are drawn over the part as client
  graphics, which only replaces a list of coordinates and is quick;
* once the hand lets go, the bodies are built as transient solids, joined and
  cut, and put into one base feature that is redefined every time, so the part
  always holds one real solid without a growing feature tree.

Sculpted bodies become smooth spline faces (core/clay_net.py). The part with
sketches and dimensions is still what core/inventor/clay.py builds.
"""
from __future__ import annotations

import functools
import os
import tempfile
import threading
import time
from typing import Optional

import numpy as np

from core import clay, clay_net
from core.inventor import clay_sat, ops
from core.inventor.ops import ModelError

GRAPHICS = "VortisClay"
CALM = 0.25         # seconds without a change before the solid is rebuilt
GAP = 0.04          # at least this long between two pictures
VOLUME_TOL = 5e-3


def cm(v) -> float:
    return float(v) / 10


def constant(app, member: str) -> int:
    """Read from Inventor's own type library, once."""
    if member not in _KNOWN:
        from core.inventor import dispatch

        _KNOWN[member] = dispatch.enum_value(app, "", member)
    return _KNOWN[member]


_KNOWN: dict = {}


# ── One body as a transient solid ─────────────────────────────────────────

def _matrix(tg, p: dict):
    m = tg.CreateMatrix()
    axes = clay.axes_of(p["quat"])
    for col in range(3):
        for row in range(3):
            m.SetCell(row + 1, col + 1, float(axes[col][row]))
    for row in range(3):
        m.SetCell(row + 1, 4, cm(p["pos"][row]))
    return m


def _flat(a) -> list:
    return [float(v) for v in np.asarray(a).ravel()]


def _curve(tg, poles: list, knots: list, weights: list):
    c = tg.CreateBSplineCurve(4, poles, knots, weights, False)
    return c[0] if isinstance(c, tuple) else c     # its lists are [in, out] and come back beside the curve


def sculpted(app, p: dict):
    """The closed spline body, still around its own centre."""
    s = clay_net.solid(p["base"], clay.skin(p) / 10)
    tg, n = app.TransientGeometry, s["n"]
    k, count = list(clay_net.knots(n)), n + 1
    d = app.TransientBRep.CreateSurfaceBodyDefinition()
    corners = [d.VertexDefinitions.Add(tg.CreatePoint(*map(float, c))) for c in s["corners"]]
    edges = [d.EdgeDefinitions.Add(corners[e["a"]], corners[e["b"]],
                                   _curve(tg, _flat(e["poles"]), k, [1.0] * count))
             for e in s["edges"]]
    shell = d.LumpDefinitions.Add().FaceShellDefinitions.Add()
    for f in s["faces"]:
        surface = tg.CreateBSplineSurface([4, 4], _flat(f["poles"]), k, k, [1.0] * (count * count), [False, False])
        loop = shell.FaceDefinitions.Add(surface, False).EdgeLoopDefinitions.Add()
        for at, against in f["loop"]:
            loop.EdgeUseDefinitions.Add(edges[at], against)
    body = d.CreateTransientSurfaceBody(app.TransientObjects.CreateNameValueMap())
    if isinstance(body, tuple):     # the error map comes back beside the body
        body = body[0]
    if body is None:
        raise ModelError(f"Inventor could not close the skin of {p['name']}")
    return body


def _standing(p: dict):
    """The skin of a body where it stands, in cm."""
    return (clay.skin(p) @ np.array(clay.axes_of(p["quat"])) + np.array(p["pos"])) / 10


def loaded(app, p: dict):
    """The same body where it stands, read from one small file. None when Inventor did not take it whole."""
    fd, path = tempfile.mkstemp(".sat", "clay")
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            f.write(clay_sat.text(clay_net.solid(p["base"], _standing(p))))
        found = app.TransientBRep.ReadFromFile(path)
        body = found.Item(1) if found.Count == 1 else None
        want = volume_mm3(p)
        good = body is not None and bool(body.IsSolid) and abs(_volume(body) - want) <= VOLUME_TOL * want
        return body if good else None
    except Exception as e:
        print(f"[Clay] Inventor did not read {p['name']}, building it face by face: {e}")
        return None
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def transient(app, p: dict):
    if p["kind"] == clay.FREE:
        body = loaded(app, p)
        if body is not None:
            return body
    brep, tg = app.TransientBRep, app.TransientGeometry
    sx, sy, sz = (cm(v) / 2 for v in p["size"])
    if p["kind"] == clay.FREE:
        body = sculpted(app, p)
    elif p["kind"] == "box":
        box = tg.CreateBox()
        box.MinPoint, box.MaxPoint = tg.CreatePoint(-sx, -sy, -sz), tg.CreatePoint(sx, sy, sz)
        body = brep.CreateSolidBlock(box)
    elif p["kind"] == "sphere":
        body = brep.CreateSolidSphere(tg.CreatePoint(0, 0, 0), sx)
    else:
        body = brep.CreateSolidCylinderCone(tg.CreatePoint(0, 0, -sz), tg.CreatePoint(0, 0, sz), sx, sx,
                                            0.0 if p["kind"] == "cone" else sx)
    brep.Transform(body, _matrix(tg, p))
    return body


def volume_mm3(p: dict) -> float:
    if p["kind"] == clay.FREE:
        return clay_net.volume(p["base"], clay.skin(p))
    from core.inventor.clay import volume_of

    return volume_of(p)


def _volume(body) -> float:
    return float(body.Volume(0.001)) * 1000


def _looks(p: dict) -> tuple:
    """Everything the transient body of a part depends on."""
    net = tuple(map(float, np.asarray(p["net"]).ravel())) if p["kind"] == clay.FREE else ()
    return p["kind"], p.get("base"), tuple(p["size"]), tuple(p["quat"]), tuple(p["pos"]), net


def whole(app, parts: list, checked: Optional[list] = None, made: Optional[dict] = None):
    """Every solid joined and every cut taken away, as one transient body.
    `made` keeps the single bodies from one call to the next, so only changed ones are built."""
    union, minus = constant(app, "kBooleanTypeUnion"), None
    out, used = None, {}
    for role in ("solid", "cut"):
        for p in (q for q in parts if q["role"] == role):
            key = _looks(p) if made is not None else None
            body = made.get(key) if made else None
            if body is None:
                body = transient(app, p)
            if made is not None:
                used[key] = body
            if checked is not None:
                checked.append((p["name"], volume_mm3(p), _volume(body)))
            if out is None:         # a boolean changes its first body, the kept one must stay as it is
                out = body if made is None else app.TransientBRep.Copy(body)
            elif role == "solid":
                app.TransientBRep.DoBoolean(out, body, union)
            else:
                minus = minus or constant(app, "kBooleanTypeDifference")
                app.TransientBRep.DoBoolean(out, body, minus)
    if made is not None:
        made.clear()
        made.update(used)
    return out


def add_base(app, cd, body):
    """A transient solid as a new solid body of the part."""
    feats = cd.Features.NonParametricBaseFeatures
    d = feats.CreateDefinition()
    many = app.TransientObjects.CreateObjectCollection()
    many.Add(body)
    d.BRepEntities = many
    d.OutputType = constant(app, "kSolidOutputType")
    return feats.AddByDefinition(d)


# ── Triangles ─────────────────────────────────────────────────────────────

@functools.lru_cache(maxsize=None)
def _triangles(base: str):
    return np.array(clay_net.triangles(base))


def picture(parts: list) -> tuple[list, list]:
    """(coordinates in cm, 1-based corner numbers) of all solid bodies where they stand."""
    xyz, tri, base = [], [], 0
    for p in parts:
        if p["role"] == "cut":
            continue
        pts = _standing(p)
        xyz.append(pts)
        tri.append(_triangles(clay.made_as(p)) + base + 1)
        base += len(pts)
    if not xyz:
        return [], []
    return np.concatenate(xyz).ravel().tolist(), np.concatenate(tri).tolist()


class Mirror:
    """The part document that follows the desk. Lives on the Inventor thread."""

    def __init__(self, app, name: str = ""):
        ops.new_part(app, name)
        self.app, self.doc = app, app.ActiveDocument
        self.cd = self.doc.ComponentDefinition
        self.feature = None
        self.graphics = self.data = self.node = self.coords = self.index = None
        self.corners: list = []
        self.made: dict = {}                    # transient bodies of the last solid
        self.drawn: Optional[bool] = None       # the triangles are shown instead of the solid; None: not known
        self.view = None

    def alive(self) -> bool:
        try:
            return bool(self.doc.InternalName)
        except Exception:
            return False

    def _begin(self) -> None:
        def fresh(collection):
            try:
                return collection.AddNonTransacting(GRAPHICS)
            except Exception:
                return collection.Add(GRAPHICS)

        self.data = fresh(self.doc.GraphicsDataSetsCollection)
        self.graphics = fresh(self.cd.ClientGraphicsCollection)
        self.coords, self.index = self.data.CreateCoordinateSet(1), self.data.CreateIndexSet(2)
        self.node = self.graphics.AddNode(1)

    def show(self, parts: list) -> None:
        xyz, tri = picture(parts)
        if not xyz:
            return
        if self.graphics is None:
            self._begin()
        self.coords.PutCoordinates(xyz)
        if tri != self.corners:
            self.index.PutIndices(tri)
            if not self.corners:
                g = self.node.AddTriangleGraphics()
                g.CoordinateSet, g.CoordinateIndexSet = self.coords, self.index
            self.corners = tri
        self._switch(True)
        self._update()

    def _switch(self, drawn: bool) -> None:
        """Triangles or solid. Asking Inventor what is visible costs more than a picture, so only on a change."""
        if self.drawn is drawn:
            return
        self.drawn = None
        if self.node is not None:
            self.node.Visible = drawn
        self._solid_visible(not drawn)
        self.view = self.app.ActiveView
        self.drawn = drawn

    def _update(self) -> None:
        try:
            self.view.Update()
        except Exception:       # that window was closed: find the current one next time
            self.drawn = None
            raise

    def _solid_visible(self, on: bool) -> None:
        bodies = self.cd.SurfaceBodies
        for i in range(1, bodies.Count + 1):
            if bool(bodies.Item(i).Visible) != on:
                bodies.Item(i).Visible = on

    def build(self, parts: list) -> None:
        self.drawn = None       # a rebuilt body can come back hidden or shown
        if not any(p["role"] == "solid" for p in parts):
            if self.feature is not None:
                self.feature.Delete()
                self.feature = None
        else:
            body = whole(self.app, parts, made=self.made)
            if self.feature is None:
                self.feature = add_base(self.app, self.cd, body)
                try:
                    ops.set_view(self.app, "iso")
                except Exception:
                    pass
            else:
                try:
                    self.feature.Redefine(body)
                except Exception:
                    self.feature.Delete()
                    self.feature = add_base(self.app, self.cd, body)
        self._switch(False)
        self._update()


# ── Keeping up with the hands ─────────────────────────────────────────────

class Follower:
    """Sends only the newest state of the desk, one call to Inventor at a time."""

    def __init__(self, call, told, clock=time.monotonic):
        self.call, self.told, self.clock = call, told, clock
        self._new = threading.Condition()
        self._next: Optional[tuple] = None
        self._stop = False
        self.mirror: Optional[Mirror] = None
        self.error = ""

    def __call__(self, parts: list, moving: bool) -> None:
        with self._new:
            self._next = (parts, moving)
            self._new.notify()

    def stop(self) -> None:
        with self._new:
            self._stop = True
            self._new.notify()

    def _take(self) -> Optional[tuple]:
        with self._new:
            while self._next is None and not self._stop:
                self._new.wait()
            if self._stop:
                return None
            if not self._next[1]:       # let go: wait for a calm moment, the hand may be back at once
                end = self.clock() + CALM
                while not self._stop and self._next and not self._next[1] and self.clock() < end:
                    self._new.wait(max(0.0, end - self.clock()))
            got, self._next = self._next, None
            return None if self._stop else got

    def run(self) -> None:
        while (got := self._take()) is not None:
            parts, moving = got
            t0 = self.clock()
            try:
                self.call(lambda app: self._draw(parts, moving))
                if not moving and self.error:
                    self.error = ""
                    self.told("live")
            except Exception as e:
                if not self._alive():
                    self.told("gone")
                    return
                if not moving:
                    self.error = str(e)
                    self.told(f"error {e}")
            rest = GAP - (self.clock() - t0)
            if moving and rest > 0:
                time.sleep(rest)

    def _alive(self) -> bool:
        try:
            return bool(self.call(lambda app: self.mirror is not None and self.mirror.alive()))
        except Exception:
            return False

    def _draw(self, parts: list, moving: bool) -> None:
        (self.mirror.show if moving else self.mirror.build)(parts)


_LOCK = threading.Lock()
_NOW: list = []
_KEPT: list = []        # the part of a paused desk, taken up again when it opens


def start(desk, name: str = "") -> str:
    from core.inventor.com import InventorUnavailable
    from core.inventor.service import service

    with _LOCK:
        if _NOW:
            return "Inventor is already following the desk."
        svc = service()

        def call(fn, launch=False, timeout=60.0):
            svc._quiet_until = time.monotonic() + 2.0
            return svc.worker.call(fn, launch=launch, timeout=timeout)

        def told(what: str) -> None:
            from core.hud_state import STATE

            if what == "gone":
                stop(desk)
                STATE.toast("INVENTOR · PART CLOSED, NOT FOLLOWING")
            elif what == "live":
                desk.set_link("live")
            else:
                print(f"[Clay] Inventor: {what}")
                desk.set_link("error")

        f = Follower(call, told)
        desk.set_link("starting")
        parts, made = desk.scene(), []

        def begin(app):
            kept = _KEPT.pop() if _KEPT else None
            fresh = kept is None or not kept.alive()
            f.mirror = Mirror(app, name) if fresh else kept
            made.append(fresh)
            f.mirror.build(parts)

        try:
            call(begin, launch=True, timeout=300.0)
        except Exception as e:
            desk.set_link("")
            if f.mirror is not None and made[0]:
                try:
                    call(lambda app: f.mirror.doc.Close(True))
                except Exception:
                    pass
            text = str(e) if isinstance(e, (InventorUnavailable, ModelError)) else f"{type(e).__name__}: {e}"
            return f"Not done: Inventor cannot follow the desk ({text})."
        _NOW.append(f)
        desk.follow = f
        desk.set_link("live")
        threading.Thread(target=f.run, daemon=True, name="clay-follow").start()
        f(desk.scene(), False)
        return "Inventor follows the desk: every change shows there too."


def stop(desk, forget: bool = False) -> str:
    """The part stays open in Inventor as it last was. After `forget` the next start makes a new part."""
    was = bool(_NOW)
    for f in list(_NOW):
        f.stop()
        _NOW.remove(f)
        _KEPT[:] = [f.mirror]
    if forget:
        _KEPT.clear()
    desk.follow = None
    desk.set_link("")
    return "Inventor no longer follows; the part stays open there." if was else "Inventor was not following."

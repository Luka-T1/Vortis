"""Inventor for voice and hands: one queue, camera motion merged between
frames, and every modeling command read back from the model afterwards."""
from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Optional

from core.copilot import copilot
from core.inventor import axes, kernel, mesh, ops, plan, sizes
from core.inventor.com import ComWorker, InventorUnavailable

from core.user_dirs import folder as _user_folder

EXPORT_DIR = _user_folder("documents") / "Vortis" / "Inventor"
SHAPES = {"box": "rectangle", "rectangle": "rectangle", "cylinder": "circle", "circle": "circle",
          "polygon": "polygon", "slot": "slot"}
MODELING = {"new_part", "pull", "resize", "extrude", "hole", "revolve", "fillet", "chamfer", "shell", "pattern",
            "parameter", "undo", "redo", "mirror", "lighten", "plan"}
PROPOSED = {"fillet": ("radius", sizes.fillet), "chamfer": ("distance", sizes.chamfer),
            "shell": ("thickness", sizes.wall)}
RUN_TIMEOUT = 120


class InventorService:
    def __init__(self, worker: Optional[ComWorker] = None):
        self.worker = worker or ComWorker()
        self.worker.on_idle(self._apply_camera)
        self._lock = threading.Lock()
        self._orbit = [0.0, 0.0]
        self._pan = [0.0, 0.0]
        self._zoom = 0.0
        self.last: dict = {}
        self.steps = 0
        self.connected = False
        self._connect_t: Optional[float] = None
        self.mesh_version = 0
        self._active = 0
        self._quiet_until = 0.0
        self.doc_steps = 0
        self._f1 = None
        self._versions = None
        self.worker.on_idle(self._watch_f1)

    def quiet(self) -> bool:
        return self._active > 0 or time.monotonic() < self._quiet_until

    def ensure_running(self) -> str:
        try:
            name = self.worker.call(lambda app: app.ActiveDocument.DisplayName if app.ActiveDocument else "",
                                    launch=True, timeout=120)
        except InventorUnavailable as e:
            return str(e)
        except Exception as e:
            return f"Inventor does not respond: {e}"
        self.connected = True
        return f"Inventor ready{' · ' + name if name else ''}"

    def _try_connect(self) -> None:
        now = time.monotonic()
        if self._connect_t is not None and now - self._connect_t < 5.0:
            return
        self._connect_t = now

        def done(fut) -> None:
            if not fut.cancelled() and fut.exception() is None:
                self.connected = True

        try:
            self.worker.submit(lambda app: app.Caption, launch=False).add_done_callback(done)
        except Exception:
            pass

    def camera(self, op: str, dx: float, dy: float) -> None:
        if not self.connected:
            self._try_connect()
            return
        if getattr(self.worker, "_app", True) is None:
            self._try_connect()
        if self.quiet():
            return
        with self._lock:
            if op == "orbit":
                self._orbit[0] += dx
                self._orbit[1] += dy
            elif op == "pan":
                self._pan[0] += dx
                self._pan[1] += dy
            elif op == "zoom":
                self._zoom += dx

    def _apply_camera(self, app) -> None:
        with self._lock:
            orbit, pan, zoom = tuple(self._orbit), tuple(self._pan), self._zoom
            self._orbit, self._pan, self._zoom = [0.0, 0.0], [0.0, 0.0], 0.0
        if orbit == (0.0, 0.0) and pan == (0.0, 0.0) and not zoom:
            return
        ops.move_camera(app, orbit, pan, zoom)

    def f1(self):
        if self._f1 is None:
            from core.inventor.f1_watch import F1Watch

            self._f1 = F1Watch()
        return self._f1

    def versions(self):
        if self._versions is None:
            from core.inventor.versions import Versions

            self._versions = Versions(EXPORT_DIR / "Versions")
        return self._versions

    def _restore(self, app, p: dict) -> str:
        """Go back to a version; the document is a new one afterwards, so nothing of the old may be reused."""
        before = str(ops.part(app)[0].InternalName)
        try:
            text = self.versions().restore(app, p)
        finally:
            kernel.forget()
            self.doc_steps = 0
        self.f1().carry(before, str(app.ActiveDocument.InternalName))
        self.last = ops.summary(app)
        self.steps += 1
        self._refresh_mesh(app)
        self._advise(app)
        return text

    def _watch_f1(self, app) -> None:
        """Check an F1 part again when it was changed by hand in Inventor."""
        if self.quiet():
            return
        try:
            news = self.f1().poll(app)
        except Exception:
            return  # Inventor is busy with a dialog or a command; the next poll tries again
        if not news:
            return
        text, aloud = news
        try:
            from core.hud_state import STATE

            STATE.toast(text)
        except Exception:
            pass
        speak = copilot().speaker
        if aloud and speak:
            try:
                speak(text)
            except Exception:
                pass

    def _step(self, app, action: str, params: dict) -> str:
        if action == "f1_check":
            return self.f1().command(app, params)
        text = self._run(app, action, params)
        return text + self.f1().after_step(app)

    def view_command(self, name: str) -> None:
        if self.quiet():
            return
        if name in ("undo", "redo"):
            if self.doc_steps <= 0:
                return
            self.worker.submit(lambda app: getattr(ops, name)(app))
        else:
            self.worker.submit(lambda app: ops.set_view(app, name))

    # An eighth of a turn, a quarter of the picture, a step closer: (orbit, pan, zoom)
    LOOKS = {"turn_left": ((-0.156, 0.0), (0.0, 0.0), 0.0), "turn_right": ((0.156, 0.0), (0.0, 0.0), 0.0),
             "turn_up": ((0.0, -0.156), (0.0, 0.0), 0.0), "turn_down": ((0.0, 0.156), (0.0, 0.0), 0.0),
             "slide_left": ((0.0, 0.0), (-0.17, 0.0), 0.0), "slide_right": ((0.0, 0.0), (0.17, 0.0), 0.0),
             "slide_up": ((0.0, 0.0), (0.0, -0.17), 0.0), "slide_down": ((0.0, 0.0), (0.0, 0.17), 0.0),
             "closer": ((0.0, 0.0), (0.0, 0.0), 0.3), "farther": ((0.0, 0.0), (0.0, 0.0), -0.4)}

    def look(self, where: str) -> str:
        """Turn, slide or zoom the picture of the model by voice, the way the hands do."""
        step = self.LOOKS.get(str(where or "").strip().lower())
        if step is None:
            return "Say how: " + ", ".join(self.LOOKS) + "."
        try:
            self.worker.call(lambda app: ops.move_camera(app, *step), timeout=20)
        except InventorUnavailable as e:
            return str(e)
        except Exception as e:
            return f"The view was not changed: {_com_message(e)}"
        self.connected = True
        return "Done. Say one or two words at most."

    def _propose(self, app, action: str, p: dict) -> dict:
        key, rule = PROPOSED.get(action, (None, None))
        if key and not p.get(key):
            p = dict(p, **{key: rule(ops.summary(app).get("size_mm"))})
        return p

    def _plan(self, app, p: dict) -> str:
        info = ops.summary(app)
        if not info.get("bodies"):
            raise ops.ModelError("open a part with a body first")
        shape = plan.shape_of(p.get("points") or [], float(p.get("grid") or 0))
        if shape is None:
            raise ops.ModelError("the drawing is not a circle, rectangle, slot or point")
        try:
            act, q, text = plan.to_call(shape, str(p.get("tool") or "draw"), info["size_mm"][2])
        except ValueError as e:
            raise ops.ModelError(str(e)) from e
        self._model(app, act, q)
        return text

    def _lighten(self, app, p: dict) -> str:
        info = ops.summary(app)
        if not info.get("bodies"):
            raise ops.ModelError("open a part with a body first")
        (x0, y0, _), (x1, y1, _) = info["box_mm"]
        try:
            layout = sizes.lighten(x1 - x0, y1 - y0, info["size_mm"][2], ((x0 + x1) / 2, (y0 + y1) / 2))
        except ValueError as e:
            raise ops.ModelError(str(e)) from e
        _, cd = ops.part(app)
        gap = max(sizes.MIN_LIGAMENT, layout["diameter"] * 0.5)
        points = sizes.clear_of(layout["points"], layout["diameter"], ops.cut_regions(cd), gap)
        if not points:
            raise ops.ModelError("no room for lightening holes clear of the existing cuts")
        left = len(layout["points"]) - len(points)
        done = ops.holes(app, {"points": points, "diameter": layout["diameter"], "depth": "through"})
        share = layout["removed"] * len(points) / len(layout["points"])
        note = f", {left} left out to stay clear of existing cuts" if left else ""
        return f"{done} in {layout['cols']} x {layout['rows']}{note}, about {share * 100:.0f}% of the top face"

    def _threaded_hole(self, app, p: dict) -> str:
        """A real tapped hole through the kernel, so the thread is checked against Inventor's own table."""
        _, cd = ops.part(app)
        if not ops.has_body(cd):
            raise ops.ModelError("no body to cut")
        at = [ops.cm(p.get("x") or 0) * 10, ops.cm(p.get("y") or 0) * 10, ops.bounds(cd)[1][2] * 10]
        spec = {"size": p["thread"], "pitch": p.get("pitch") or "coarse", "depth": p.get("thread_depth") or "full"}
        res = kernel.for_app(app).run("feature", {
            "type": "hole", "face": {"side": "top", "at": at}, "positions": [{"at": at}],
            "depth": p.get("depth") or "through", "thread": spec})
        if not res["ok"]:
            raise ops.ModelError(res["message"].removeprefix("Not done: ").rstrip("."))
        t = res["data"]["thread"][0]
        return f"threaded hole {t['ThreadDesignation']} {t['Class']} at {at[0]:g}, {at[1]:g} mm"

    def _drawing(self, app, p: dict) -> str:
        from core.inventor import drawing

        k = kernel.for_app(app)
        name = str(k.doc.DisplayName).rsplit(".", 1)[0]
        path = p.get("path") or str(EXPORT_DIR / f"{name}-{time.strftime('%Y%m%d-%H%M%S')}.pdf")
        done = drawing.make(k, path)
        text = f"Drawing saved as {done['path']}, scale {done['scale']}, {done['dimensions']} dimensions"
        if done["missing"]:
            text += ". Not dimensioned: " + "; ".join(done["missing"][:5])
        return text + ". Fillets, chamfers and pocket depths may need dimensions by hand; check it before making the part."

    def _model(self, app, action: str, p: dict) -> str:
        p = self._propose(app, action, p)
        if action == "mirror":
            return ops.mirror(app, p)
        if action == "lighten":
            return self._lighten(app, p)
        if action == "plan":
            return self._plan(app, p)
        if action == "new_part":
            return ops.new_part(app, p.get("name") or "")
        if action == "extrude":
            return ops.extrude(app, SHAPES.get(p.get("shape") or "rectangle", p.get("shape")), p)
        if action == "pull":
            return ops.pull_face(app, p)
        if action == "resize":
            return ops.resize_axis(app, p)
        if action == "hole" and p.get("thread"):
            return self._threaded_hole(app, p)
        if action == "hole":
            q = dict(p, operation="cut", distance=p.get("depth") or "through")
            return ops.extrude(app, "circle", q)
        if action == "revolve":
            return ops.revolve(app, p)
        if action == "fillet":
            return ops.fillet(app, p)
        if action == "chamfer":
            return ops.chamfer(app, p)
        if action == "shell":
            return ops.shell(app, p)
        if action == "pattern":
            return ops.pattern(app, p)
        if action == "parameter":
            return ops.set_parameter(app, p)
        if action == "undo":
            if self.doc_steps <= 0:
                raise ops.ModelError("nothing to undo in this part")
            self.doc_steps = max(0, self.doc_steps - int(p.get("count") or 1))
            return ops.undo(app, p.get("count") or 1)
        if action == "redo":
            return ops.redo(app, p.get("count") or 1)
        raise ops.ModelError(f"unknown command '{action}'")

    def _run(self, app, action: str, p: dict) -> str:
        if action in MODELING:
            before = None
            if action not in ("new_part",):
                before = ops.summary(app).get("features")
            done = self._model(app, action, p)
            if action == "new_part":
                self.doc_steps = 0
            elif action not in ("undo", "redo"):
                self.doc_steps += 1
            info = ops.summary(app)
            self.last = info
            self.steps += 1
            self._refresh_mesh(app)
            if action not in ("new_part", "undo", "redo", "parameter", "resize") and before is not None \
                    and info.get("features", 0) <= before:
                raise ops.ModelError("Inventor did not add the feature")
            try:
                app.ActiveView.Update()
            except Exception:
                pass
            self._advise(app)
            return f"Done: {done}. Check: {ops.describe(info)}."
        if action == "air_draw":
            from core import airshape

            shape = p.get("shape") or {}
            act, q = airshape.to_params(shape, float(p.get("thickness") or 20))
            if not act:
                return f"Drawn {airshape.describe(shape)} cannot be modelled as a solid."
            try:
                info = ops.summary(app)
            except Exception:
                info = None
            if info is None:
                self._run(app, "new_part", {})
            elif info.get("bodies"):
                q.update(operation="join", on="top")
            return self._run(app, act, q)
        if action == "from_image":
            from core.inventor import photo

            spec = p["spec"]
            with ops.frozen(app):
                done = photo.build(app, spec)
                self.doc_steps = len(done) - 1
                info = ops.summary(app)
                self.last = info
                self.steps += 1
                self._refresh_mesh(app)
                self._advise(app)
            return (f"Modelled from the picture: {photo.describe(spec)}. Sizes are estimated "
                    f"({spec.get('confidence', 'low')} confidence, scale from {spec.get('scale_from') or 'proportions'}); "
                    f"give one real measurement to rescale. Check: {ops.describe(info)}.")
        if action == "from_clay":
            from core.inventor import clay

            with ops.frozen(app):
                done = clay.from_desk(app, p["parts"], str(p.get("name") or ""))
            self.doc_steps = 0
            info = ops.summary(app)
            self.last = info
            self.steps += 1
            self._refresh_mesh(app)
            self._advise(app)
            try:
                ops.set_view(app, "iso")
            except Exception:
                pass  # the part is built; only the camera did not move
            return f"Built in Inventor: {clay.report(done)}. Check: {ops.describe(info)}."
        if action == "holo":
            if not self._refresh_mesh(app):
                raise ops.ModelError("open a part with a body first")
            return f"Hologram updated, version {self.mesh_version}."
        if action == "suggest":
            self._advise(app)
            return copilot().describe()
        if action == "accept":
            s = copilot().find(p.get("id") or p.get("index"))
            if not s:
                return "There is no suggestion to accept."
            if not s.steps:
                return f"{s.title}: this one needs your decision, tell me what to change."
            done = []
            for step_action, step_params in s.steps:
                done.append(self._run(app, step_action, dict(step_params)))
            copilot().dismissed.add(s.id)
            return " ".join(done)
        if action == "skip":
            return "Skipped." if copilot().dismiss(p.get("id") or p.get("index")) else "Nothing to skip."
        if action == "view":
            return ops.set_view(app, (p.get("view") or "iso").lower()).capitalize() + "."
        if action == "material":
            done = ops.set_material(app, p)
            return f"{done[:1].upper()}{done[1:]}. {ops.describe(ops.summary(app))}."
        if action == "image":
            done = ops.image_underlay(app, p)
            return f"{done[:1].upper()}{done[1:]}."
        if action == "mass":
            m = ops.mass_props(app)
            cog = m.get("cog_mm")
            at = f", centre of mass {cog[0]:g} / {cog[1]:g} / {cog[2]:g} mm" if cog else ""
            return f"Mass {m['mass_g']:g} g, volume {m['volume_cm3']:g} cm3{at}."
        if action == "status":
            info = ops.summary(app)
            self.last = info
            return f"{info['name']}: {ops.describe(info)}."
        if action == "parameters":
            rows = ops.list_parameters(app)
            return "; ".join(f"{n} = {e}" for n, e in rows[:20]) or "The part has no parameters."
        if action == "save":
            return ops.save(app, p.get("path") or "").capitalize() + "."
        if action == "version_save":
            return self.versions().save(app, p)
        if action == "versions":
            return self.versions().list(app)
        if action == "version_compare":
            return self.versions().compare(app, p)
        if action == "version_restore":
            return self._restore(app, p)
        if action == "drawing":
            return self._drawing(app, p)
        if action == "export":
            fmt = (p.get("format") or "stl").lower().lstrip(".")
            if fmt not in ("stl", "step", "stp", "pdf", "dwg", "obj"):
                raise ops.ModelError(f"format '{fmt}' is not supported")
            EXPORT_DIR.mkdir(parents=True, exist_ok=True)
            path = p.get("path") or str(EXPORT_DIR / f"{ops.summary(app)['name'].rsplit('.', 1)[0]}"
                                                     f"-{time.strftime('%Y%m%d-%H%M%S')}"
                                                     f".{'stp' if fmt == 'step' else fmt}")
            return ops.export(app, path).capitalize() + "."
        raise ops.ModelError(f"unknown command '{action}'")

    def run(self, action: str, params: Optional[dict] = None) -> str:
        params = {k: v for k, v in (params or {}).items() if v not in (None, "")}
        if action == "from_image" and "spec" not in params:
            try:
                params["spec"] = self._read_photo(params)
            except ops.ModelError as e:
                return f"Not done: {e}."
        launch = action in ("new_part", "air_draw", "from_image", "from_clay")
        self._active += 1
        try:
            text = self.worker.call(lambda app: self._step(app, action, params), launch=launch, timeout=RUN_TIMEOUT)
            self.connected = True
        except InventorUnavailable as e:
            return f"{e}."
        except ops.ModelError as e:
            return f"Not done: {e}."
        except TimeoutError:
            return (f"Inventor is still busy with {action.replace('_', ' ')} after {RUN_TIMEOUT // 60} minutes; "
                    "check the model before the next command.")
        except Exception as e:
            return f"Inventor refused the command: {_com_message(e)}."
        finally:
            self._active -= 1
            self._quiet_until = time.monotonic() + (3.0 if action == "new_part" else 0.8)
        self._publish(action)
        return text

    def _read_photo(self, p: dict) -> dict:
        from core.inventor import photo

        path = p.get("path")
        if not path:
            from core.pictures import newest_image

            found = newest_image()
            if found is None:
                raise ops.ModelError("no picture found in Pictures, Downloads or Desktop")
            path = str(found)
        if not Path(path).exists():
            raise ops.ModelError(f"the picture {path} does not exist")
        spec = photo.analyze_many(path)
        if spec is None:
            raise ops.ModelError("the picture could not be read; try a sharper photo")
        known = {k: p[k] for k in ("length", "width", "height") if p.get(k)}
        return photo.validate(photo.rescale(spec, known) if known else spec)

    def _advise(self, app) -> None:
        try:
            copilot().update(ops.profile(app))
        except Exception:
            pass

    def _refresh_mesh(self, app) -> bool:
        try:
            self.mesh_version = mesh.publish(app)
            axes.configure(app)
            return True
        except Exception:
            return False

    def _publish(self, action: str) -> None:
        try:
            from core.hud_state import STATE

            if self.mesh_version:
                from core.hud_mirror import access_key

                from core import lifecycle

                job = lifecycle.current()
                mine = job is not None and lifecycle.registry().owns_screen(job)
                held = STATE.get("holo") or {}
                show = held.get("auto", True) and (held.get("open") or mine)
                STATE.update(holo=dict(held, ver=self.mesh_version, key=access_key(), up=axes.up(),
                                       open=bool(show),
                                       size=self.last.get("size_mm") or held.get("size")))
            STATE.toast(f"INVENTOR · {action.upper().replace('_', ' ')}")
        except Exception:
            pass


def _com_message(e: Exception) -> str:
    args = getattr(e, "args", ())
    if len(args) >= 3 and isinstance(args[2], tuple) and len(args[2]) > 2 and args[2][2]:
        return str(args[2][2]).strip()
    return str(e)


_SERVICE: Optional[InventorService] = None


def service() -> InventorService:
    global _SERVICE
    if _SERVICE is None:
        _SERVICE = InventorService()
    return _SERVICE


def job_row() -> Optional[list]:
    s = _SERVICE
    if s is None or not s.last:
        return None
    name = str(s.last.get("name") or "deo").rsplit(".", 1)[0]
    return [f"Inventor · {name}", f"{s.last.get('features', 0)} karakt.", 1]

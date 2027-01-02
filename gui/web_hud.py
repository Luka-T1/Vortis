"""The reactor HUD as the window's home screen.

The page in gui/web_hud/hud.html draws everything; this module feeds it live
data through QWebChannel and carries its actions back to the window. The same
page and state go to the TV and the phone through core.hud_mirror.
"""
from __future__ import annotations

import os
import re
import threading
import time
from pathlib import Path

from PyQt6.QtCore import QEvent, QObject, QTimer, QUrl, pyqtSignal, pyqtSlot

from core.hud_state import STATE

PAGE = Path(__file__).resolve().parent / "web_hud" / "hud.html"
CAM_FPS = 10
CAM_REST_FPS = 2          # nobody is speaking, pointing or opening anything
CAM_AWAKE_S = 3.0
CAM_STILL_S = 10.0         # a picture in which nothing moves is sent this often
CAM_BUSY = {"SPEAKING", "THINKING", "PROCESSING"}
CAM_SIZE = (480, 270)


class Radial:
    """Hooks for the radial menu: a source of labels and a handler for picks."""

    def __init__(self):
        self.source = None
        self.handler = None

    def labels(self):
        if self.source is None:
            return None
        try:
            return self.source()
        except Exception as e:
            print(f"[HUD] radial source: {e}")
            return None

    def handle(self, item: str) -> bool:
        if self.handler is None:
            return False
        try:
            return bool(self.handler(item))
        except Exception as e:
            print(f"[HUD] radial handler: {e}")
            return True


RADIAL = Radial()


def main_menu() -> list:
    """The labels of the global radial menu, as the user arranged them."""
    from core import home_menu

    return home_menu.labels()


def available() -> bool:
    try:
        from PyQt6.QtWebChannel import QWebChannel  # noqa: F401
        from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: F401
    except Exception:
        return False
    return PAGE.exists()


class Bridge(QObject):
    state = pyqtSignal(str)
    camera = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.loaded = False

    @pyqtSlot()
    def ready(self) -> None:
        self.loaded = True
        self.push(force=True)

    @pyqtSlot(str)
    def action(self, payload: str) -> None:
        STATE.action(payload)

    def push(self, force: bool = False) -> None:
        if not self.loaded:
            return
        if not force and STATE.version() == getattr(self, "_seen", -1) and STATE.get("level", 0) <= 0.02:
            return
        version, body = STATE.snapshot()
        if force or version != getattr(self, "_seen", -1) or STATE.get("level", 0) > 0.02:
            self._seen = version
            self.state.emit(body)


def make_view(parent=None):
    from PyQt6.QtCore import QFile, QIODevice
    from PyQt6.QtWebChannel import QWebChannel
    from PyQt6.QtWebEngineCore import QWebEngineScript, QWebEngineSettings
    from PyQt6.QtWebEngineWidgets import QWebEngineView

    view = QWebEngineView(parent)
    if os.environ.get("VORTIS_HUD_DEBUG"):
        from PyQt6.QtWebEngineCore import QWebEnginePage

        class _DebugPage(QWebEnginePage):
            def javaScriptConsoleMessage(self, level, message, line, source):
                with open(os.path.expanduser("~/.vortis/hudjs.log"), "a", encoding="utf-8") as fh:
                    fh.write(f"{message}\n")

        view.setPage(_DebugPage(view))
    page = view.page()
    page.setBackgroundColor(Qt_black())
    s = page.settings()
    s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    s.setAttribute(QWebEngineSettings.WebAttribute.ShowScrollBars, False)
    try:
        page.permissionRequested.connect(lambda perm: perm.deny())
    except Exception as e:
        print(f"[HUD] permissions: {e}")
    f = QFile(":/qtwebchannel/qwebchannel.js")
    if f.open(QIODevice.OpenModeFlag.ReadOnly):
        script = QWebEngineScript()
        script.setSourceCode(bytes(f.readAll()).decode("utf-8"))
        script.setName("qwebchannel")
        script.setInjectionPoint(QWebEngineScript.InjectionPoint.DocumentCreation)
        script.setWorldId(QWebEngineScript.ScriptWorldId.MainWorld)
        page.scripts().insert(script)
        f.close()
    bridge = Bridge(view)
    channel = QWebChannel(page)
    channel.registerObject("vortis", bridge)
    page.setWebChannel(channel)
    url = QUrl.fromLocalFile(str(PAGE))
    if os.environ.get("VORTIS_HUD_DEBUG"):
        url.setQuery("dbg=1")
        page.renderProcessTerminated.connect(lambda st, code: open(os.path.expanduser("~/.vortis/hudjs.log"), "a").write(f"render process terminated {st} {code}\n"))
    view.setUrl(url)
    view._bridge, view._channel = bridge, channel
    if os.environ.get("VORTIS_HUD_DEBUG"):
        _watch(view)
    return view, bridge


def _watch(view) -> None:
    from PyQt6.QtCore import QEvent, QObject
    from PyQt6.QtCore import QTimer as _T

    t0 = time.time()
    log = os.path.expanduser("~/.vortis/hudjs.log")

    def w(msg):
        with open(log, "a", encoding="utf-8") as fh:
            fh.write(f"QT {int((time.time() - t0) * 1000)} {msg}\n")

    names = {QEvent.Type.Resize: "Resize", QEvent.Type.Show: "Show", QEvent.Type.Hide: "Hide",
             QEvent.Type.WindowStateChange: "WinState", QEvent.Type.Move: "Move",
             QEvent.Type.ParentChange: "Parent", QEvent.Type.WinIdChange: "WinId",
             QEvent.Type.ShowToParent: "ShowToParent", QEvent.Type.HideToParent: "HideToParent",
             QEvent.Type.UpdateLater: "UpdateLater"}

    class F(QObject):
        def eventFilter(self, obj, ev):
            n = names.get(ev.type())
            if n and n != "UpdateLater":
                w(f"{n} {obj.__class__.__name__}")
            return False

    f = F(view)
    view._dbgf = f
    view.installEventFilter(f)
    win = view.window()
    win.installEventFilter(f)

    def hook():
        for c in view.findChildren(QObject):
            if not getattr(c, "_dbg", False):
                c._dbg = True
                c.installEventFilter(f)

    hook()
    _T.singleShot(3000, hook)

    tm = _T(view)

    def sample():
        img = view.grab().toImage().scaled(16, 9)
        tot = 0
        for x in range(0, 16, 2):
            for y in range(0, 9, 2):
                c = img.pixelColor(x, y)
                tot += c.red() + c.green() + c.blue()
        if tot < 120:
            w(f"BLACK grab tot={tot}")

    tm.timeout.connect(sample)
    tm.start(40)
    view._dbgt = tm


def Qt_black():
    from PyQt6.QtGui import QColor

    return QColor("#010309")


class Backdrop:
    def __init__(self):
        self.emit = None
        self._started = False
        self.paused = False
        self.asleep = False
        self._awake = 0.0

    def install(self, emit) -> None:
        self.emit = emit
        if self._started:
            return
        self._started = True
        threading.Thread(target=self._pump, daemon=True, name="hud-cam").start()

    def send(self, data: str) -> None:
        if not self.emit:
            return
        try:
            self.emit(data)
        except Exception as e:
            print(f"[HUD] camera frame: {e}")

    def _encode(self, frame) -> str:
        try:
            import base64

            import cv2

            small = cv2.flip(cv2.resize(frame, CAM_SIZE, interpolation=cv2.INTER_AREA), 1)
            ok, buf = cv2.imencode(".jpg", small, [cv2.IMWRITE_JPEG_QUALITY, 55])
            if not ok:
                return ""
            return "data:image/jpeg;base64," + base64.b64encode(buf.tobytes()).decode("ascii")
        except Exception:
            return ""

    def _rate(self, now: float) -> float:
        """Every picture repaints the whole HUD, so at rest there are few of them."""
        hand = STATE.get("pointer") or {}
        if hand.get("on") or STATE.get("level", 0) > 0.02 or STATE.get("status") in CAM_BUSY:
            self._awake = now + CAM_AWAKE_S
        return CAM_FPS if now < self._awake else CAM_REST_FPS

    def _pump(self) -> None:
        from core import webcam

        was = False
        rate = 0.0
        seq = 0
        idled = False
        from core.stillness import Stillness

        still = Stillness(CAM_STILL_S)
        while True:
            on = bool(STATE.get("camera_backdrop")) and not self.paused and not self.asleep
            if on != was:
                was = on
                idled = False
                still.reset()
                from core import sensors

                if on:
                    rate = self._rate(time.monotonic())
                    webcam.need("backdrop", rate)
                    sensors.start("camera backdrop", "camera",
                                  stop=lambda: STATE.update(camera_backdrop=False))
                else:
                    webcam.drop("backdrop")
                    if not STATE.get("camera_backdrop"):
                        sensors.stop("camera backdrop")
            if not on:
                time.sleep(0.25)
                continue
            tick = time.monotonic()
            want = self._rate(tick)
            if want != rate:
                rate = want
                webcam.need("backdrop", rate)
            seq, frame = webcam.latest(seq, 1.5)
            if frame is None:
                if not idled:
                    idled = True
                    self.send("idle")
                continue
            idled = False
            data = self._encode(frame) if rate > CAM_REST_FPS or still.moved(frame) else b""
            if data:
                self.send(data)
            end = tick + 1.0 / rate
            while (left := end - time.monotonic()) > 0:
                time.sleep(min(left, 0.1))
                if rate < CAM_FPS and self._rate(time.monotonic()) > rate:
                    break


BACKDROP = Backdrop()


class Cover(QObject):
    PERIOD_MS = 400

    def __init__(self, view):
        super().__init__(view)
        from PyQt6.QtGui import QGuiApplication

        self.view = view
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check)
        self.timer.start(self.PERIOD_MS)
        QGuiApplication.instance().focusWindowChanged.connect(lambda _w: self.check())

    def check(self) -> None:
        from core import occlusion

        view = self.view
        win = view.window()
        if not view.isVisible() or win.isMinimized():
            return
        try:
            seen = not occlusion.covered(int(win.winId()))
        except Exception as e:
            print(f"[HUD] occlusion check: {e}")
            seen = True
        page = view.page()
        if page.isVisible() != seen:
            page.setVisible(seen)
        BACKDROP.paused = not seen
INTRO_MS = 3500


def _current_look() -> dict:
    from memory.config_manager import get_ui_look
    return get_ui_look()


def set_ui_look(**opts) -> dict:
    """Validate, save and push appearance options to the HUD, live (no restart)."""
    from memory.config_manager import save_ui_look
    look = save_ui_look(opts)
    STATE.update(ui_look=look)
    return look


def enter_home() -> None:
    from memory.config_manager import get_camera_home

    if get_camera_home():
        STATE.update(camera_backdrop=True)
        _hands_with_camera(True)


def _hands_with_camera(on: bool) -> None:
    if on:
        from core.gesture_modes import hands

        hands(True)


def camera_backdrop(on: bool | None = None) -> str:
    new = (not bool(STATE.get("camera_backdrop"))) if on is None else bool(on)
    STATE.update(camera_backdrop=new)
    from memory.config_manager import save_camera_home

    save_camera_home(new)
    _hands_with_camera(new)
    STATE.toast("CAMERA BACKDROP " + ("ON" if new else "OFF"))
    return "Camera backdrop on." if new else "Camera backdrop off."


class Feeder:
    def __init__(self, win):
        self.win = win
        self._models_t = 0.0
        self._readings_t = 0.0
        self._ollama = False
        self._cfg_t = 0.0
        self._cfg: dict = {}
        self._menu_sig: tuple = ([], "")
        self._err_v = -1
        from core.devices import TvProbe

        self._tv = TvProbe()

    def config(self) -> dict:
        if time.time() - self._cfg_t > 5:
            self._cfg_t = time.time()
            try:
                from memory.config_manager import load_api_keys

                self._cfg = load_api_keys() or {}
            except Exception:
                self._cfg = {}
        return self._cfg

    def _probe_ollama(self) -> None:
        from core import models

        try:
            self._ollama = models._ollama_up(models.ollama_config(models.settings())["base_url"])
        except Exception:
            self._ollama = False

    def models(self, cfg: dict) -> list:
        if time.time() - self._models_t > 30:
            self._models_t = time.time()
            threading.Thread(target=self._probe_ollama, daemon=True).start()
        from core import models

        try:
            return models.rows()
        except Exception:
            return []

    def live(self, cfg: dict) -> bool:
        prov = cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {}
        return bool(cfg.get("gemini_api_key")) and str(prov.get("mode") or "").lower() != "pipeline"

    def devices(self, cfg: dict) -> list:
        from core import devices, phone_link, sensors, tv
        from core.hud_mirror import _MIRROR

        host = tv.target()
        on_tv = _MIRROR.viewing(host.split(":")[0]) if _MIRROR and host else 0
        hands = STATE.get("hands") or {}
        rows = devices.rows(
            tv_host=host, tv_online=self._tv.poll(host),
            viewers=(_MIRROR.viewers if _MIRROR else 0) - on_tv, tv_viewing=bool(on_tv),
            phone_token=bool(phone_link.read_config().get("TELEGRAM_BOT_TOKEN")),
            phone_running=any(t.name == "phone-link" and t.is_alive() for t in threading.enumerate()),
            muted=bool(getattr(self.win, "_muted", False)),
            mic_name=str(cfg.get("input_device") or ""),
            gestures_on=cfg.get("gestures", True) is not False,
            hands_seen=bool(hands.get("count")), hands_on="gestures" in sensors.active().get("camera", []),
        )
        return rows + [self.duet_row()]

    @staticmethod
    def duet_row() -> list:
        from core import duet_status

        try:
            text, ok, note = duet_status.line()
        except Exception:
            text, ok, note = "Duet: stanje nepoznato", False, "status nije pročitan"
        return [text, "OK" if ok else "KASNI", ok, note]

    def errors(self) -> None:
        from core.errlog import ERRORS

        if ERRORS.version != self._err_v:
            self._err_v = ERRORS.version
            STATE.update(errors=ERRORS.rows(12))

    def tasks(self) -> list:
        out = []
        try:
            from core.inventor.service import job_row

            row = job_row()
            if row:
                out.append(row)
        except Exception:
            pass
        try:
            from core.tasks import desktop

            eng = desktop.engine()
            for x in (eng.list(8) if eng else []):
                st = x.get("status")
                if st in ("running", "queued", "scheduled"):
                    b, u = x.get("budget") or {}, x.get("used") or {}
                    prog = min(0.95, (u.get("rounds") or 0) / max(1, b.get("rounds") or 12))
                    out.append([x.get("title") or "task", "running" if st == "running" else "queued", prog])
                elif st == "done" and len(out) < 4:
                    out.append([x.get("title") or "task", "done", 1])
        except Exception:
            pass
        return out[:4]

    @staticmethod
    def task_strip() -> dict:
        from core import task_strip

        try:
            return task_strip.snapshot()
        except Exception as e:
            print(f"[HUD] task strip: {e}")
            return {"rows": [], "more": 0}

    def plugins(self) -> None:
        """The plugins panel: filled only while it is open, closed after a
        while without interaction (core/hud_views.AUTO_HIDE)."""
        from core import hud_views

        hud_views.expire()
        if "plugins" not in hud_views.open_views():
            return
        get = getattr(self.win, "get_plugins", None)
        try:
            rows = hud_views.plugin_rows(get() if callable(get) else [])
        except Exception:
            rows = []
        STATE.update(plugins=rows)

    def inbox(self) -> None:
        from core.inbox import INBOX

        STATE.update(inbox=INBOX.rows(6))

    def tick(self) -> None:
        cfg = self.config()
        models = self.models(cfg)
        STATE.update(
            name=(cfg.get("assistant_name") or "VORTIS").upper(),
            models=models, devices=self.devices(cfg),
            tasks=self.tasks(), task_strip=self.task_strip(), dock=self.dock(),
        )
        self.plugins()
        self.errors()
        self.inbox()
        self.menu()
        self.readings()

    def readings(self) -> None:
        """Processor and memory for the Arc Core. Nothing is sent while the middle is empty."""
        if (STATE.get("ui_look") or {}).get("centre") != "arc" or time.time() - self._readings_t < 3:
            return
        self._readings_t = time.time()
        from gui.metrics import _metrics

        snap = _metrics.snapshot()
        STATE.update(metrics={k: round(float(snap.get(k) or 0)) for k in ("cpu", "mem")})

    @staticmethod
    def dock() -> list:
        from core.dock import dock

        return [[i["label"], i["kind"]] for i in dock().items()]

    def menu(self) -> None:
        from core import appmenu

        kind = appmenu.track({os.getpid()})
        hooked = RADIAL.labels()
        if hooked:
            title, labels = hooked
            labels = list(labels)
        elif getattr(self.win, "_menu_global", False):
            labels, title = main_menu() + ["APP"], "HUD"
        else:
            labels, title = [n for n, _ in appmenu.items(kind)] + ["HUD"], appmenu.TITLES[kind]
        if (labels, title) != self._menu_sig:
            self._menu_sig = (labels, title)
            STATE.update(menu=labels, menu_app=title)


_LAST: dict = {}
_SEQ = [0]
_STYLE_RE = re.compile(r"(font-family|font-size|font-weight|font-style|line-height|margin[-a-z]*|-qt-[-a-z]+|text-indent)\s*:[^;\"]*;?", re.I)


def show_doc(title: str, *, tag: str = "", text: str = "", html: str = "", image: str = "",
             file: str = "", keep: bool = False) -> None:
    _SEQ[0] += 1
    doc = {"id": _SEQ[0], "title": title or "", "tag": tag or time.strftime("%H:%M"),
           "text": text or "", "html": html or "", "keep": keep}
    if image:
        doc["image"], doc["file"] = image, file
    _LAST["doc"] = doc
    from core import clay

    if clay.is_open():
        clay.desk().hide()  # one thing at a time; the bodies stay on the desk
    STATE.update(doc=doc)


def show_errors() -> None:
    from core.errlog import ERRORS

    rows = ERRORS.rows()
    if not rows:
        show_doc("Errors", tag="NONE", text="No errors since Vortis started.")
        return
    lines = [f"- `{t}` **{src}** {text}" + (f" (x{n})" if n > 1 else "") for t, src, text, n in reversed(rows)]
    show_doc("Errors", tag=f"{len(rows)} LOGGED", text="\n".join(lines))


def close_doc() -> bool:
    if STATE.get("doc"):
        STATE.update(doc=None)
        return True
    return False


def _clean_html(raw: str) -> str:
    m = re.search(r"<body[^>]*>(.*)</body>", raw or "", re.S | re.I)
    body = m.group(1) if m else (raw or "")
    body = re.sub(r"<style.*?</style>", "", body, flags=re.S | re.I)
    return _STYLE_RE.sub("", body)


def _image(path: str, title: str) -> None:
    from core.hud_mirror import mirror

    name = Path(path).name
    m = mirror()
    ref = m.publish(path)
    show_doc(title or name, tag="IMAGE", image=ref, file=f"http://127.0.0.1:{m.port}/img/{ref}?k={m.key}")


class _Overlay(QObject):
    """Keeps every panel inside the HUD: the content panel never opens below
    it, and the quiz floats over the reactor instead of splitting the window."""

    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.host = win._hud_cam_stack
        self.quiz = win._quiz_panel
        win._content_panel.hide()
        win._content_panel.installEventFilter(self)
        self.quiz.hide()
        self.quiz.setParent(self.host)
        self.host.installEventFilter(self)
        win._reveal_below_hud = self.reveal

    def eventFilter(self, obj, event):
        if obj is self.win._content_panel and event.type() == QEvent.Type.Show:
            QTimer.singleShot(0, obj.hide)
        elif obj is self.host and event.type() == QEvent.Type.Resize:
            self.place()
        return False

    def place(self) -> None:
        r = self.host.rect()
        w, h = min(760, int(r.width() * 0.62)), min(520, int(r.height() * 0.7))
        self.quiz.setGeometry((r.width() - w) // 2, (r.height() - h) // 2, w, h)

    def reveal(self, panel, _want: int = 0) -> None:
        win = self.win
        if panel is self.quiz:
            self.place()
            self.quiz.show()
            self.quiz.raise_()
            return
        prev = _LAST.get("doc") or {}
        title = win._content_title_lbl.text()
        html = _clean_html(win._content_display.toHtml())
        show_doc(title, html=html, keep=bool(STATE.get("doc")) and prev.get("title") == title)


def attach(win) -> bool:
    """Swap the window's painted command center for the reactor page."""
    try:
        from memory.config_manager import load_api_keys

        if load_api_keys().get("hud_web", True) is False or not available():
            return False
        view, bridge = make_view()
    except Exception as e:
        print(f"[HUD] web view unavailable: {e}")
        return False

    stack = win._hud_cam_stack
    stack.removeWidget(win.hud)
    stack.insertWidget(0, view)
    stack.setCurrentIndex(0)
    win.hud.setParent(win)
    win.hud.hide()
    win.web_hud = view
    BACKDROP.install(bridge.camera.emit)
    for w in (win._topbar, win._cc_left, win._cc_right, win._dock):
        w.hide()
    footer = getattr(win, "_footer", None)
    if footer is not None:
        footer.hide()

    STATE.update(name=win._assistant_name.upper(), menu=main_menu(),
                 hint="", ui_look=_current_look())
    win._log_sig.connect(STATE.log)
    win._state_sig.connect(lambda s: STATE.update(status=str(s)))
    win._hands_sig.connect(lambda n, g, sc, lk: STATE.merge("hands", count=n, gesture=g, score=round(sc, 2)))
    STATE.on_action = lambda payload: win._web_action_sig.emit(payload)
    win._web_action_sig.connect(lambda p: on_action(win, p))
    from core import sensors

    sensors.subscribe(lambda: STATE.update(sensors=sensors.listing()))
    STATE.update(sensors=sensors.listing())

    for w in (win.hud, win._topbar, win._cc_left, win._cc_right, win._dock):
        for tmr in w.findChildren(QTimer):
            tmr.stop()
    body = getattr(win, "_body_layout", None)
    if body is not None:
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
    win._center_split.setHandleWidth(0)
    win._web_overlay = _Overlay(win)
    win._content_sig.disconnect()
    win._content_sig.connect(lambda title, text: show_doc(str(title or ""), text=str(text or "")))
    win._image_open_sig.disconnect()
    win._image_open_sig.connect(_image)

    from core import lifecycle

    lifecycle.registry().listen(kept_off_screen)
    from core import revolver

    revolver.install(RADIAL, say=lambda text: _say(win, text))
    feeder = Feeder(win)
    win._web_feeder = feeder
    from core import home_menu

    home_menu.on_change(feeder.menu)
    slow = QTimer(win)
    slow.timeout.connect(feeder.tick)
    slow.start(1000)
    fast = QTimer(win)
    fast.timeout.connect(bridge.push)
    fast.start(50)
    win._web_timers = (slow, fast)
    win._web_cover = Cover(view)
    feeder.tick()
    QTimer.singleShot(INTRO_MS, enter_home)
    from core import approval

    approval.enable()
    try:
        from core.hud_mirror import mirror

        mirror()
    except Exception as e:
        print(f"[HUD] mirror: {e}")
    return True


def kept_off_screen(job, status: str, note: str) -> None:
    from core import lifecycle

    if (status == lifecycle.COMPLETED and job.views and not job.shown
            and not lifecycle.registry().owns_screen(job)):
        from core.inbox import INBOX

        INBOX.add("TASK", f"{job.title} is ready · say 'show it'", key=f"job-{id(job)}")
        STATE.toast(f"{job.title.upper()[:40]} READY · ASK TO SHOW IT")


def _say(win, text: str) -> None:
    if win.on_text_command:
        threading.Thread(target=win.on_text_command, args=(text,), daemon=True).start()


def _bg(fn, *args) -> None:
    threading.Thread(target=fn, args=args, daemon=True).start()


def _tv() -> None:
    from core import tv

    STATE.toast("TV · OPENING")
    said = tv.show_hud()
    print(f"[TV] {said}")
    if said == tv.ON_TV:
        STATE.toast(said.upper())
    else:
        show_doc("TV", text=said)       # what to do does not fit in a toast


def _inventor() -> None:
    from core.inventor.service import service

    STATE.toast("INVENTOR · CONNECTING")
    STATE.toast(service().ensure_running().upper()[:60])


def _pull(face, distance) -> None:
    from core.inventor.service import service

    try:
        STATE.toast(service().run("pull", {"face": int(face), "distance": float(distance)}).upper()[:60])
    except (TypeError, ValueError):
        pass


def _plan(payload: dict) -> None:
    from core.inventor.service import service

    points = payload.get("points") or []
    if not isinstance(points, list) or len(points) > 2000:
        return
    params = {"points": points, "tool": str(payload.get("tool") or "draw"), "grid": payload.get("grid") or 0}
    STATE.toast(service().run("plan", params).upper()[:60])


def _copilot(op: str, key) -> None:
    from core.inventor.service import service

    STATE.toast(service().run(op, {"id": key}).upper()[:60])


def _send(target: str) -> None:
    if target == "tv":
        _tv()
        return
    if target in ("stl", "step"):
        from core.inventor.service import service

        STATE.toast(service().run("export", {"format": target}).upper()[:60])


def _resize(axis, value) -> None:
    from core.inventor.service import service

    STATE.toast(service().run("resize", {"axis": axis, "value": value}).upper()[:60])


def _clay(payload: dict) -> None:
    from core import clay

    try:
        clay.desk().touch(payload)
    except (clay.ClayError, TypeError) as e:
        STATE.toast(str(e).upper()[:60])
        clay.desk().publish()


def _clay_open() -> None:
    from core import clay

    clay.open_desk()


DROP_HANDLERS: dict = {}


def _phone_open(win) -> None:
    from core.hud_mirror import mirror

    STATE.update(card={"title": "PHONE / TV", "tag": "",
                       "rows": [[mirror().url(), "", ""]]})
    win._open_remote()


def _phone(win, card: str) -> None:
    from core import confirm
    from core.hud_mirror import mirror

    name = {"holo": "part", "doc": "document"}.get(card, "list")

    def run() -> str:
        if card == "doc" and _LAST.get("doc"):
            STATE.update(doc=_LAST["doc"])
        win._web_action_sig.emit({"type": "phone_open"})
        return "Mirrored to the phone."

    confirm.request("hud_phone", "MIRROR TO PHONE",
                    f"Show the {name} on the phone at {mirror().url()}", run)
    STATE.toast("CONFIRM ON SCREEN")


def _drop(win, card: str, target: str) -> None:
    handler = DROP_HANDLERS.get((card, target)) or DROP_HANDLERS.get(("*", target))
    try:
        if handler:
            handler(win, card)
        elif card == "holo" and target in ("tv", "stl", "step"):
            _send(target)
        elif target == "tv":
            _tv()
        elif target == "phone":
            _phone(win, card)
        else:
            STATE.toast("NO ACTION FOR THIS DROP")
    except Exception as e:
        STATE.toast(f"DROP: {e}"[:60])


def _dock_open(label: str) -> None:
    from core.dock import dock
    from plugins.hud_panels import _open

    item = dock().find(label)
    if item:
        STATE.toast(_open(item).upper()[:60])


def _holo() -> None:
    from core.hud_mirror import access_key
    from core.inventor.service import service

    held = STATE.get("holo") or {}
    STATE.update(holo=dict(held, key=access_key(), open=True, auto=True))
    STATE.toast(service().run("holo").upper()[:60])


def on_action(win, payload: dict) -> None:
    from core import inputlock

    if inputlock.held() and inputlock.has_pin():
        return
    kind = payload.get("type")
    if kind == "camera":
        camera_backdrop(payload.get("on"))
        return
    if kind == "sensors_stop":
        from core import sensors

        keys = sensors.stop_all()
        STATE.toast("STOPPED " + (", ".join(keys).upper() + " + MIC" if keys else "MIC MUTED"))
        return
    if kind == "card_drop":
        _bg(_drop, win, str(payload.get("card") or ""), str(payload.get("target") or ""))
        return
    if kind == "phone_open":
        _phone_open(win)
        return
    if kind == "listen":
        if win.on_wake_manual and win.wake_get_state and (win.wake_get_state() or {}).get("enabled"):
            win.on_wake_manual()
        else:
            win._toggle_mute()
        return
    if kind == "holo_pull":
        _bg(_pull, payload.get("face"), payload.get("distance"))
        return
    if kind == "holo_plan":
        _bg(_plan, payload)
        return
    if kind == "copilot":
        op = "accept" if payload.get("op") == "accept" else "skip"
        _bg(_copilot, op, payload.get("id"))
        return
    if kind == "holo_send":
        _bg(_send, str(payload.get("target") or ""))
        return
    if kind == "holo_resize":
        _bg(_resize, payload.get("axis"), payload.get("value"))
        return
    if kind == "clay":
        _clay(payload)
        return
    if kind == "holo_close":
        STATE.update(holo=dict(STATE.get("holo") or {}, open=False, auto=False))
        return
    if kind == "dismiss":
        STATE.update(card=None, doc=None)
        return
    if kind == "view_touch":
        from core import hud_views

        hud_views.touch(str(payload.get("view") or ""))
        return
    if kind == "approval":
        from core import approval

        approval.answer(payload.get("id"), payload.get("ok") is True)
        return
    if kind == "errors":
        show_errors()
        return
    if kind == "formula":
        _bg(_formula, str(payload.get("id") or ""), str(payload.get("say") or ""))
        return
    if kind == "repo":
        _bg(_repo, payload)
        return
    if kind == "social":
        _bg(_social, payload)
        return
    if kind == "open":
        url = str(payload.get("url") or "")
        if url.startswith(("http://", "https://")):
            import webbrowser

            _bg(webbrowser.open, url)
        return
    if kind == "dock":
        _bg(_dock_open, str(payload.get("label") or ""))
        return
    if kind != "menu":
        return
    item = payload.get("item")
    from core import revolver

    item = revolver.hud_item(revolver.current_kind(), str(item or "")) or item
    if RADIAL.handle(str(item or "")):
        return
    if item in ("HUD", "APP"):
        win._menu_global = item == "HUD"
        win._web_feeder.menu()
        return
    from core import appmenu

    if not getattr(win, "_menu_global", False) and item in {n for n, _ in appmenu.items(appmenu.current())}:
        _bg(appmenu.run, str(item))
        return
    win._menu_global = False
    win._web_feeder.menu()
    from core import home_menu

    entry = home_menu.find(str(item or ""))
    if entry is not None and entry["kind"] == "builtin":
        run_builtin(win, entry["target"])
    elif entry is not None:
        _bg(_menu_run, win, str(item))
    elif str(item or "").lower() in home_menu.BUILTINS:
        run_builtin(win, str(item).lower())


def _menu_run(win, label: str) -> None:
    from core import home_menu

    STATE.toast(str(home_menu.run(label, win) or label).upper()[:60])


def _formula(sid: str, said: str) -> None:
    from core import lab
    from core.formula.desk import desk

    if sid and sid == lab.current().get("id"):
        desk().click(said)


def _repo(payload: dict) -> None:
    from core import repo_check

    result = repo_check.handle_click(payload)
    STATE.toast(result["message"][:60].upper())
    repo_check.show_fix(str(payload.get("id") or ""), notice=result["message"])


def _social(payload: dict) -> None:
    from core import social_queue

    if payload.get("op") == "fix":
        from core import repo_fix, social_pack

        result = repo_fix.handle_click(payload)
        STATE.toast(result["message"][:60].upper())
        social_pack.show(notice=result["message"])
        return
    if payload.get("op") == "watch":
        from core import social_pack

        result = social_pack.handle_click(payload)
        STATE.toast(result["message"][:60].upper())
        social_pack.show(notice=result["message"])
        return
    if payload.get("op") == "publish":
        STATE.toast("OBJAVLJUJEM...")
    result = social_queue.handle_click(payload)
    STATE.toast(result["message"][:60].upper())
    social_queue.show_package(notice=result["message"])


def run_builtin(win, name: str) -> str:
    """The HUD's own features behind the menu: the pick itself shows the result."""
    name = str(name or "").lower()
    if name == "inventor":
        try:
            from core.gesture_modes import set_mode

            set_mode("inventor", sticky=True)
        except Exception:
            pass
        _bg(_inventor)
    elif name == "holo":
        _bg(_holo)
    elif name == "clay":
        _bg(_clay_open)
    elif name == "tv":
        _bg(_tv)
    elif name == "phone":
        _phone_open(win)
    elif name == "camera":
        camera_backdrop(True)
    elif name == "view":
        if not close_doc() and _LAST.get("doc"):
            STATE.update(doc=_LAST["doc"])
    elif name == "memory":
        win._swap(win._right_panel, win._cc_right)
        win._cc_right.hide()
    else:
        return ""
    return name.upper()

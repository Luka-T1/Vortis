"""The reactor HUD as the window's home screen.

The page in gui/web_hud/hud.html draws everything; this module feeds it live
data through QWebChannel and carries its actions back to the window. The same
page and state go to the TV and the phone through core.hud_mirror.
"""
from __future__ import annotations

import platform
import threading
import time
from pathlib import Path

import psutil
from PyQt6.QtCore import QEvent, QObject, QTimer, QUrl, pyqtSignal, pyqtSlot

from core.hud_state import STATE

PAGE = Path(__file__).resolve().parent / "web_hud" / "hud.html"
MENU = ["INVENTOR", "TV EKRAN", "TELEFON", "HAKATONI", "GRAFIK", "MEMORIJA"]


def available() -> bool:
    try:
        from PyQt6.QtWebChannel import QWebChannel  # noqa: F401
        from PyQt6.QtWebEngineWidgets import QWebEngineView  # noqa: F401
    except Exception:
        return False
    return PAGE.exists()


class Bridge(QObject):
    state = pyqtSignal(str)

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
    page = view.page()
    page.setBackgroundColor(Qt_black())
    s = page.settings()
    s.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True)
    s.setAttribute(QWebEngineSettings.WebAttribute.ShowScrollBars, False)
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
    view.setUrl(QUrl.fromLocalFile(str(PAGE)))
    view._bridge, view._channel = bridge, channel
    return view, bridge


def Qt_black():
    from PyQt6.QtGui import QColor

    return QColor("#010309")


class Feeder:
    def __init__(self, win):
        self.win = win
        self._models_t = 0.0
        self._ollama = False
        self._cfg_t = 0.0
        self._cfg: dict = {}
        psutil.cpu_percent(percpu=True)

    def config(self) -> dict:
        if time.time() - self._cfg_t > 5:
            self._cfg_t = time.time()
            try:
                from memory.config_manager import load_api_keys

                self._cfg = load_api_keys() or {}
            except Exception:
                self._cfg = {}
        return self._cfg

    def system(self) -> dict:
        from gui.command_center import telemetry

        t = telemetry()
        try:
            bat = psutil.sensors_battery()
        except Exception:
            bat = None
        return {
            "cpu": round(psutil.cpu_percent(), 1),
            "ram": round(psutil.virtual_memory().percent, 1),
            "cores": [round(v) for v in psutil.cpu_percent(percpu=True)][:8],
            "down": round(t.down, 2), "up": round(t.up, 2), "temp": None,
            "battery": round(bat.percent) if bat else None,
            "plugged": bool(bat.power_plugged) if bat else True,
            "processes": t.processes, "uptime": t.uptime,
        }

    def _probe_ollama(self) -> None:
        import urllib.request

        try:
            with urllib.request.urlopen("http://127.0.0.1:11434/api/tags", timeout=1.5):
                self._ollama = True
        except Exception:
            self._ollama = False

    def models(self, cfg: dict) -> list:
        if time.time() - self._models_t > 30:
            self._models_t = time.time()
            threading.Thread(target=self._probe_ollama, daemon=True).start()
        prov = cfg.get("providers") if isinstance(cfg.get("providers"), dict) else {}
        pipeline = str(prov.get("mode") or "").lower() == "pipeline"
        live = bool(cfg.get("gemini_api_key")) and not pipeline
        claude = "claude_account" in str(prov) or bool(cfg.get("deep_think", True))
        from importlib.util import find_spec

        whisper = find_spec("faster_whisper") is not None
        return [
            ["GEMINI LIVE", "razgovor", 1 if live else 0, "AKTIVAN" if live else "ISKLJUČEN", live],
            ["CLAUDE", "duboko razmišljanje", .85 if claude else 0, "SPREMAN" if claude else "NEMA", pipeline],
            ["OLLAMA", "brzo, lokalno", .6 if self._ollama else 0, "LOKALNO" if self._ollama else "UGAŠEN", False],
            ["WHISPER", "bez interneta", .3 if whisper else 0, "REZERVA" if whisper else "NEMA", False],
        ]

    def devices(self) -> list:
        from core import tv
        from core.hud_mirror import _MIRROR

        tv_text, tv_ok = tv.status()
        viewers = _MIRROR.viewers if _MIRROR else 0
        return [
            [f"PC · {platform.node().upper()}", "LOKALNO", True],
            ["TV · FOX ANDROID", tv_text, tv_ok],
            ["TELEFON / EKRANI", f"{viewers} GLEDA" if viewers else "QR U MENIJU", viewers > 0],
        ]

    def tasks(self) -> list:
        out = []
        try:
            from core.hackathons import last_summary

            row = last_summary()
            if row:
                out.append(row)
        except Exception:
            pass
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
                    out.append([x.get("title") or "zadatak", "radi" if st == "running" else "čeka", prog])
                elif st == "done" and len(out) < 4:
                    out.append([x.get("title") or "zadatak", "gotovo", 1])
        except Exception:
            pass
        return out[:4]

    def sats(self, cfg: dict, models: list) -> list:
        hands = STATE.get("hands") or {}
        voice = "GEMINI LIVE" if models[0][4] else "PIPELINE"
        return [
            ["GLAS", f"{voice} · ELEVENLABS" if cfg.get("tts_engine") == "elevenlabs" else voice],
            ["MISAO", f"CLAUDE · {models[1][3]}"],
            ["VID", f"KAMERA · {'RUKA' if hands.get('count') else 'ČEKA'}"],
            ["MEMORIJA", "PROFIL · LOKALNO"],
        ]

    def tick(self) -> None:
        cfg = self.config()
        models = self.models(cfg)
        loc = cfg.get("location") if isinstance(cfg.get("location"), dict) else {}
        STATE.update(
            name=(cfg.get("assistant_name") or "VORTIS").upper(),
            place=str(loc.get("city") or cfg.get("city") or "BEOGRAD").upper(),
            sys=self.system(), models=models, devices=self.devices(),
            tasks=self.tasks(), sats=self.sats(cfg, models),
        )


class _KeepHudLarge(QObject):
    def __init__(self, split, panel, parent=None):
        super().__init__(parent)
        self.split, self.panel = split, panel
        panel.installEventFilter(self)

    def eventFilter(self, obj, event):
        if obj is self.panel and event.type() == QEvent.Type.Show:
            QTimer.singleShot(0, self.resize)
        return False

    def resize(self) -> None:
        sizes = self.split.sizes()
        total = sum(sizes) or self.split.height()
        new = [0] * len(sizes)
        new[self.split.indexOf(self.panel)] = int(total * 0.3)
        new[0] = total - int(total * 0.3)
        self.split.setSizes(new)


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
    for w in (win._topbar, win._cc_left, win._cc_right, win._dock):
        w.hide()
    footer = getattr(win, "_footer", None)
    if footer is not None:
        footer.hide()

    STATE.update(name=win._assistant_name.upper(), menu=MENU,
                 hint="ŠTIPNI ILI DRŽI KLIK: RADIJALNI MENI · DVOKLIK: SLUŠAJ")
    win._log_sig.connect(STATE.log)
    win._state_sig.connect(lambda s: STATE.update(status=str(s)))
    win._hands_sig.connect(lambda n, g, sc, lk: STATE.merge("hands", count=n, gesture=g, score=round(sc, 2)))
    STATE.on_action = lambda payload: win._web_action_sig.emit(payload)
    win._web_action_sig.connect(lambda p: on_action(win, p))

    win._center_split.setStretchFactor(0, 5)
    win._web_keeper = _KeepHudLarge(win._center_split, win._content_panel, win)

    feeder = Feeder(win)
    win._web_feeder = feeder
    slow = QTimer(win)
    slow.timeout.connect(feeder.tick)
    slow.start(1000)
    fast = QTimer(win)
    fast.timeout.connect(bridge.push)
    fast.start(50)
    win._web_timers = (slow, fast)
    feeder.tick()
    try:
        from core.hud_mirror import mirror

        mirror()
    except Exception as e:
        print(f"[HUD] mirror: {e}")
    return True


def _say(win, text: str) -> None:
    if win.on_text_command:
        threading.Thread(target=win.on_text_command, args=(text,), daemon=True).start()


def _bg(fn, *args) -> None:
    threading.Thread(target=fn, args=args, daemon=True).start()


def _tv() -> None:
    from core import tv

    STATE.toast(tv.show_hud().upper()[:60])


def _hackathons() -> None:
    from core import hackathons

    STATE.toast("SKENIRAM HAKATONE")
    try:
        hackathons.scan()
    except Exception as e:
        STATE.toast(f"RADAR: {e}"[:60])
        return
    hackathons.show_card()


def _inventor() -> None:
    from core.inventor.service import service

    STATE.toast("INVENTOR · POVEZUJEM")
    STATE.toast(service().ensure_running().upper()[:60])


def on_action(win, payload: dict) -> None:
    kind = payload.get("type")
    if kind == "listen":
        if win.on_wake_manual and win.wake_get_state and (win.wake_get_state() or {}).get("enabled"):
            win.on_wake_manual()
        else:
            win._toggle_mute()
        return
    if kind == "dismiss":
        STATE.update(card=None)
        return
    if kind != "menu":
        return
    item = payload.get("item")
    if item == "INVENTOR":
        try:
            from core.gesture_modes import set_mode

            set_mode("inventor", sticky=True)
        except Exception:
            pass
        _bg(_inventor)
    elif item == "TV EKRAN":
        _bg(_tv)
    elif item == "TELEFON":
        from core.hud_mirror import mirror

        STATE.update(card={"title": "HUD NA TELEFONU", "tag": "ISTA MREŽA",
                           "rows": [["Otvori na telefonu ili TV-u", "", mirror().url()]]})
        win._open_remote()
    elif item == "HAKATONI":
        _bg(_hackathons)
    elif item == "GRAFIK":
        win._content_panel.setVisible(not win._content_panel.isVisible())
    elif item == "MEMORIJA":
        win._swap(win._right_panel, win._cc_right)
        win._cc_right.hide()

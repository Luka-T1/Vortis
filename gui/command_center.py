"""The command-center layout: top bar, diagnostic columns, the arc reactor at
the centre and the app dock along the bottom, drawn in software like the rest
of the HUD."""
from __future__ import annotations

import json
import math
import threading
import time
import urllib.request
from collections import deque
from typing import Callable, Optional

import psutil
from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import (QBrush, QColor, QFont, QLinearGradient, QPainter,
                         QPainterPath, QPen, QRadialGradient)
from PyQt6.QtWidgets import QSizePolicy, QWidget

from core import swap

from gui.hud import HudCanvas
from gui.style import px_font

BG = QColor("#02070d")
PANEL = QColor(4, 18, 30, 235)
EDGE = QColor("#123a55")
EDGE_HI = QColor("#1f6f9a")
CYAN = QColor("#2fc4ff")
CYAN_HI = QColor("#8be3ff")
CYAN_DIM = QColor("#1a6f99")
TEXT = QColor("#cfefff")
TEXT_DIM = QColor("#5f9fbf")
GREEN = QColor("#39f5a0")
AMBER = QColor("#ffb347")
RED = QColor("#ff4d6d")

VERSION = "JARVIS OS Ver. 2.0.1"


def alpha(c: QColor, a: float) -> QColor:
    out = QColor(c)
    out.setAlphaF(max(0.0, min(1.0, a)))
    return out


def font(size: int, weight=QFont.Weight.Normal, spacing: float = 1.0) -> QFont:
    return px_font(size, weight, spacing=spacing)


class Telemetry:
    """Live machine numbers, sampled on a background thread once a second."""

    def __init__(self):
        self.cores = [0.0, 0.0, 0.0, 0.0]
        self.cpu = 0.0
        self.ram = 0.0
        self.swap = 0.0
        self.up = 0.0
        self.down = 0.0
        self.history: deque = deque([0.0] * 60, maxlen=60)
        self.processes = 0
        self.battery: Optional[float] = None
        self.plugged = True
        self.boot = time.time()
        self.weather: dict = {}
        self._swap_t = 0.0
        self._net = psutil.net_io_counters()
        self._net_t = time.time()
        self._weather_t = 0.0
        threading.Thread(target=self._loop, daemon=True, name="telemetry").start()

    def _loop(self) -> None:
        from core.sleep_mode import AWAKE

        psutil.cpu_percent(percpu=True)
        while True:
            AWAKE.wait()
            try:
                self._sample()
            except Exception:
                pass
            if time.time() - self._weather_t > 900:
                self._weather_t = time.time()
                threading.Thread(target=self._fetch_weather, daemon=True).start()
            time.sleep(1.0)

    def _sample(self) -> None:
        per = psutil.cpu_percent(percpu=True) or [0.0]
        cores = (per + [0.0] * 4)[:4] if len(per) <= 4 else [
            sum(per[i::4]) / len(per[i::4]) for i in range(4)]
        self.cores = cores
        self.cpu = sum(per) / len(per)
        self.ram = psutil.virtual_memory().percent
        now, net = time.time(), psutil.net_io_counters()
        if now - self._swap_t >= 30.0:
            self._swap_t = now
            self.swap = swap.percent()
        dt = max(0.2, now - self._net_t)
        self.up = (net.bytes_sent - self._net.bytes_sent) * 8 / dt / 1e6
        self.down = (net.bytes_recv - self._net.bytes_recv) * 8 / dt / 1e6
        self._net, self._net_t = net, now
        self.history.append(self.down + self.up)
        self.processes = len(psutil.pids())
        try:
            bat = psutil.sensors_battery()
        except Exception:
            bat = None
        if bat is not None:
            self.battery, self.plugged = float(bat.percent), bool(bat.power_plugged)

    def _fetch_weather(self) -> None:
        try:
            from memory.config_manager import load_api_keys

            loc = load_api_keys().get("location") or {}
        except Exception:
            loc = {}
        lat, lon = loc.get("lat", 44.8125), loc.get("lon", 20.4612)
        url = ("https://api.open-meteo.com/v1/forecast?latitude=%s&longitude=%s"
               "&current=temperature_2m,relative_humidity_2m,surface_pressure" % (lat, lon))
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                cur = json.loads(r.read().decode()).get("current", {})
            self.weather = {"temp": cur.get("temperature_2m"),
                            "humidity": cur.get("relative_humidity_2m"),
                            "pressure": cur.get("surface_pressure")}
        except Exception:
            pass

    @property
    def uptime(self) -> str:
        s = int(time.time() - self.boot)
        return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"

    @property
    def health(self) -> int:
        load = max(self.cpu, self.ram)
        return int(max(40, min(100, 100 - max(0.0, load - 70) * 1.2)))


TELEMETRY: Optional[Telemetry] = None


def telemetry() -> Telemetry:
    global TELEMETRY
    if TELEMETRY is None:
        TELEMETRY = Telemetry()
    return TELEMETRY


def panel_frame(p: QPainter, r: QRectF, title: str = "", tag: str = "") -> QRectF:
    cut = 10.0
    path = QPainterPath()
    path.moveTo(r.left() + cut, r.top())
    path.lineTo(r.right(), r.top())
    path.lineTo(r.right(), r.bottom() - cut)
    path.lineTo(r.right() - cut, r.bottom())
    path.lineTo(r.left(), r.bottom())
    path.lineTo(r.left(), r.top() + cut)
    path.closeSubpath()
    p.fillPath(path, PANEL)
    p.setPen(QPen(EDGE, 1.2))
    p.drawPath(path)
    p.setPen(QPen(EDGE_HI, 2))
    p.drawLine(QPointF(r.left() + cut, r.top()), QPointF(r.left() + cut + 40, r.top()))
    p.drawLine(QPointF(r.right() - 30, r.bottom()), QPointF(r.right() - cut, r.bottom()))
    if title:
        p.setFont(font(11, QFont.Weight.DemiBold, 1.5))
        p.setPen(TEXT)
        p.drawText(QRectF(r.left() + 14, r.top() + 8, r.width() - 28, 18),
                   Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, title)
        if tag:
            p.setFont(font(8, QFont.Weight.Normal, 1.2))
            p.setPen(TEXT_DIM)
            p.drawText(QRectF(r.left() + 14, r.top() + 8, r.width() - 28, 18),
                       Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, tag)
    return QRectF(r.left() + 14, r.top() + 32, r.width() - 28, r.height() - 42)


def bar_row(p: QPainter, r: QRectF, label: str, value: float, text: str) -> None:
    p.setFont(font(10, QFont.Weight.Medium, 1.0))
    p.setPen(TEXT)
    p.drawText(QRectF(r.left(), r.top(), 60, r.height()),
               Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, label)
    p.setPen(TEXT)
    p.drawText(QRectF(r.right() - 44, r.top(), 44, r.height()),
               Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, text)
    track = QRectF(r.left() + 64, r.center().y() - 2, r.width() - 64 - 52, 4)
    p.fillRect(track, QColor(20, 50, 70))
    fill = QRectF(track.left(), track.top(), track.width() * max(0.0, min(1.0, value / 100)), track.height())
    g = QLinearGradient(fill.left(), 0, fill.right(), 0)
    g.setColorAt(0, CYAN_DIM)
    g.setColorAt(1, CYAN_HI)
    p.fillRect(fill, QBrush(g))
    p.fillRect(QRectF(fill.right() - 2, fill.top() - 1, 2, fill.height() + 2), CYAN_HI)


def ring(p: QPainter, c: QPointF, rad: float, value: float, width: float = 6,
         col: QColor = CYAN, spin: float = 0.0) -> None:
    p.setPen(QPen(QColor(20, 55, 80), width))
    p.drawEllipse(c, rad, rad)
    pen = QPen(col, width)
    pen.setCapStyle(Qt.PenCapStyle.FlatCap)
    p.setPen(pen)
    p.drawArc(QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2),
              int((90 - spin) * 16), int(-360 * 16 * max(0.0, min(1.0, value / 100))))


def humanoid(p: QPainter, cx: float, top: float, h: float, col: QColor) -> None:
    u = h / 8.0
    p.setPen(QPen(col, 1.4))
    p.setBrush(alpha(col, 0.12))
    p.drawEllipse(QPointF(cx, top + u * 0.55), u * 0.45, u * 0.55)
    torso = QPainterPath()
    torso.moveTo(cx - u * 1.1, top + u * 1.4)
    torso.lineTo(cx + u * 1.1, top + u * 1.4)
    torso.lineTo(cx + u * 0.75, top + u * 3.6)
    torso.lineTo(cx - u * 0.75, top + u * 3.6)
    torso.closeSubpath()
    p.drawPath(torso)
    p.setBrush(alpha(CYAN_HI, 0.9))
    p.drawEllipse(QPointF(cx, top + u * 2.0), u * 0.18, u * 0.18)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for s in (-1, 1):
        p.drawLine(QPointF(cx + s * u * 1.1, top + u * 1.45), QPointF(cx + s * u * 1.45, top + u * 3.1))
        p.drawLine(QPointF(cx + s * u * 1.45, top + u * 3.1), QPointF(cx + s * u * 1.55, top + u * 4.4))
        p.drawLine(QPointF(cx + s * u * 0.45, top + u * 3.6), QPointF(cx + s * u * 0.6, top + u * 5.8))
        p.drawLine(QPointF(cx + s * u * 0.6, top + u * 5.8), QPointF(cx + s * u * 0.55, top + u * 7.8))
    p.setPen(QPen(alpha(col, 0.35), 0.8))
    for i in range(1, 8):
        y = top + u * i
        p.drawLine(QPointF(cx - u * 0.9, y), QPointF(cx + u * 0.9, y))


class ColumnBase(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFixedWidth(300)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Expanding)
        self.t = telemetry()
        self._phase = 0.0
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._tick)
        self._tmr.start(100)

    def _tick(self) -> None:
        self._phase = (self._phase + 2.0) % 360
        if self.isVisible():
            self.update()

    def slots(self, weights) -> list:
        H = self.height() - 8
        gap = 12
        total = sum(weights)
        avail = H - gap * (len(weights) - 1)
        out, y = [], 4.0
        for w in weights:
            h = avail * w / total
            out.append(QRectF(4, y, self.width() - 8, h))
            y += h + gap
        return out


class LeftColumn(ColumnBase):
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), BG)
        t = self.t
        r1, r2, r3, r4, r5 = self.slots((1.05, 1.3, 0.85, 1.35, 1.05))

        b = panel_frame(p, r1, "SYSTEM DIAGNOSTICS")
        cy = b.center().y()
        p.setPen(QPen(CYAN, 1.6))
        path = QPainterPath()
        x0 = b.left() + 4
        for i in range(36):
            x = x0 + i * 1.1
            y = cy + (math.sin(i * 0.9 + self._phase * 0.05) * 6 if 12 < i < 24 else 0)
            path.moveTo(x, y) if i == 0 else path.lineTo(x, y)
        p.drawPath(path)
        ring(p, QPointF(x0 + 20, cy), 22, 75, 3, CYAN_DIM, self._phase)
        p.setFont(font(22, QFont.Weight.DemiBold, 0.5))
        p.setPen(TEXT)
        p.drawText(QRectF(b.left() + 56, cy - 22, 120, 30), Qt.AlignmentFlag.AlignLeft, f"{t.health}%")
        p.setFont(font(8, QFont.Weight.Medium, 1.2))
        p.setPen(TEXT_DIM)
        p.drawText(QRectF(b.left() + 58, cy + 6, 140, 14), Qt.AlignmentFlag.AlignLeft, "SYSTEM HEALTH")
        big = max(0.0, min(1.0, (b.width() - 200) / 70))
        gc = QPointF(b.right() - 36 * max(big, 0.6), cy)
        for k, rad in enumerate((32, 24, 16) if big > 0.5 else ()):
            ring(p, gc, rad, 100 - k * 22, 4 - k, CYAN if k == 0 else CYAN_DIM, self._phase * (k + 1))

        b = panel_frame(p, r2, "CPU USAGE")
        rows = len(t.cores)
        rh = b.height() / max(1, rows)
        for i, v in enumerate(t.cores):
            bar_row(p, QRectF(b.left(), b.top() + i * rh, b.width(), rh), f"CORE {i + 1}", v, f"{v:.0f}%")

        b = panel_frame(p, r3, "MEMORY USAGE")
        rh = b.height() / 2
        bar_row(p, QRectF(b.left(), b.top(), b.width(), rh), "RAM", t.ram, f"{t.ram:.0f}%")
        bar_row(p, QRectF(b.left(), b.top() + rh, b.width(), rh), "SWAP", t.swap, f"{t.swap:.0f}%")

        b = panel_frame(p, r4, "NETWORK STATUS")
        p.setFont(font(10, QFont.Weight.Medium))
        for i, (lab, val) in enumerate((("UPLINK", t.up), ("DOWNLINK", t.down))):
            row = QRectF(b.left(), b.top() + i * 20, b.width(), 18)
            p.setPen(TEXT)
            p.drawText(row, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, lab)
            p.drawText(row.adjusted(110, 0, 0, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                       f"{val:.1f} Mbps")
        g = QRectF(b.left(), b.top() + 46, b.width(), b.height() - 50)
        p.setPen(QPen(QColor(18, 45, 65), 0.8))
        for k in range(1, 4):
            y = g.top() + g.height() * k / 4
            p.drawLine(QPointF(g.left(), y), QPointF(g.right(), y))
        hist = list(t.history)
        top = max(hist) or 1.0
        area = QPainterPath()
        area.moveTo(g.left(), g.bottom())
        for i, v in enumerate(hist):
            area.lineTo(g.left() + g.width() * i / (len(hist) - 1), g.bottom() - g.height() * 0.9 * v / top)
        area.lineTo(g.right(), g.bottom())
        grad = QLinearGradient(0, g.top(), 0, g.bottom())
        grad.setColorAt(0, alpha(CYAN, 0.55))
        grad.setColorAt(1, alpha(CYAN, 0.03))
        p.fillPath(area, QBrush(grad))
        p.setPen(QPen(CYAN_HI, 1.3))
        p.drawPath(area)

        b = panel_frame(p, r5, "ENVIRONMENT")
        w = t.weather
        temp, hum, pres = w.get("temp"), w.get("humidity"), w.get("pressure")
        rh = b.height() / 3
        bar_row(p, QRectF(b.left(), b.top(), b.width(), rh), "TEMP",
                ((temp or 0) + 20) * 100 / 60, f"{temp:.0f}°C" if temp is not None else "--")
        bar_row(p, QRectF(b.left(), b.top() + rh, b.width(), rh), "HUMIDITY",
                hum or 0, f"{hum:.0f}%" if hum is not None else "--")
        bar_row(p, QRectF(b.left(), b.top() + 2 * rh, b.width(), rh), "PRESSURE",
                ((pres or 960) - 960) * 100 / 90, f"{pres:.0f}" if pres is not None else "--")
        p.end()


class RightColumn(ColumnBase):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.systems: list = []
        self.diagnostics: list = []
        self.hands = 0
        self.gesture = ""
        self.gesture_score = 0.0
        self.locked = False
        self.on_systems_click: Optional[Callable[[], None]] = None

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), BG)
        r1, r2, r3 = self.slots((1.15, 1.85, 1.15))

        b = panel_frame(p, r1, "CORE SYSTEMS")
        rows = self.systems or [("BRAIN", "CLAUDE", 100, "ONLINE")]
        rh = min(36.0, b.height() / max(1, len(rows)))
        for i, (name, sub, val, state) in enumerate(rows[:4]):
            row = QRectF(b.left(), b.top() + i * rh, b.width(), rh - 4)
            ic = QRectF(row.left(), row.top() + 2, rh - 8, rh - 8)
            p.setPen(QPen(EDGE_HI, 1))
            p.setBrush(alpha(CYAN, 0.08))
            p.drawRect(ic)
            p.setBrush(Qt.BrushStyle.NoBrush)
            ok = state == "ONLINE"
            p.setPen(QPen(CYAN_HI if ok else AMBER, 1.4))
            p.drawEllipse(ic.center(), ic.width() * 0.26, ic.width() * 0.26)
            p.drawLine(QPointF(ic.center().x(), ic.top() + 3), QPointF(ic.center().x(), ic.bottom() - 3))
            box = QRectF(ic.right() + 8, row.top(), row.width() - ic.width() - 8, row.height())
            p.setPen(QPen(EDGE, 1))
            p.drawRect(box)
            p.setFont(font(10, QFont.Weight.DemiBold, 1.0))
            p.setPen(TEXT)
            p.drawText(box.adjusted(8, 1, -8, -box.height() / 2), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            p.setFont(font(7, QFont.Weight.Normal, 1.0))
            p.setPen(GREEN if ok else AMBER)
            p.drawText(box.adjusted(8, box.height() / 2, -8, -1), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, f"{sub} · {state}")
            p.setFont(font(10, QFont.Weight.Medium))
            p.setPen(TEXT)
            p.drawText(box.adjusted(8, 0, -8, 0), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       f"{val:.0f}%" if isinstance(val, (int, float)) else str(val))

        b = panel_frame(p, r2, "DIAGNOSTICS", "VORTIS")
        fig = QRectF(b.left(), b.top(), b.width() * 0.42, b.height() - 26)
        humanoid(p, fig.center().x(), fig.top() + 6, min(fig.height() - 10, fig.width() * 2.0), CYAN)
        items = self.diagnostics or [("SYSTEMS", "100%")]
        lx = b.left() + b.width() * 0.46
        rh = (b.height() - 30) / max(1, len(items))
        p.setPen(QPen(EDGE, 1))
        p.drawLine(QPointF(lx - 6, b.top()), QPointF(lx - 6, b.bottom() - 28))
        all_ok = True
        for i, (name, val) in enumerate(items):
            row = QRectF(lx, b.top() + i * rh, b.right() - lx, rh)
            ok = not str(val).upper().startswith(("OFF", "ERR", "NO"))
            all_ok = all_ok and ok
            p.setFont(font(9, QFont.Weight.Medium, 1.0))
            p.setPen(TEXT)
            p.drawText(row, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, name)
            p.setPen(TEXT if ok else AMBER)
            p.drawText(row, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, str(val))
        foot = QRectF(b.left(), b.bottom() - 22, b.width(), 22)
        p.setPen(QPen(EDGE, 1))
        p.drawRect(foot)
        p.setFont(font(9, QFont.Weight.DemiBold, 1.4))
        p.setPen(TEXT if all_ok else AMBER)
        p.drawText(foot, Qt.AlignmentFlag.AlignCenter,
                   "ALL SYSTEMS OPERATIONAL" if all_ok else "ATTENTION REQUIRED")

        b = panel_frame(p, r3, "TARGETING SYSTEM")
        rad = min(b.height() * 0.46, b.width() * 0.24)
        c = QPointF(b.left() + rad + 4, b.center().y())
        for k in (1.0, 0.7, 0.4):
            p.setPen(QPen(alpha(CYAN, 0.35 + 0.3 * k), 1.4 if k == 1.0 else 1))
            p.drawEllipse(c, rad * k, rad * k)
        p.drawLine(QPointF(c.x() - rad, c.y()), QPointF(c.x() + rad, c.y()))
        p.drawLine(QPointF(c.x(), c.y() - rad), QPointF(c.x(), c.y() + rad))
        sweep = QPainterPath()
        sweep.moveTo(c)
        sweep.arcTo(QRectF(c.x() - rad, c.y() - rad, rad * 2, rad * 2), -self._phase * 2, 40)
        sweep.closeSubpath()
        p.fillPath(sweep, alpha(CYAN, 0.25))
        for i in range(self.hands):
            a = math.radians(self._phase * 2 + 120 * i)
            p.setBrush(CYAN_HI)
            p.drawEllipse(QPointF(c.x() + math.cos(a) * rad * 0.55, c.y() + math.sin(a) * rad * 0.55), 3, 3)
        p.setBrush(Qt.BrushStyle.NoBrush)
        lx = c.x() + rad + 14
        rows = (("HANDS", str(self.hands)), ("GESTURE", (self.gesture or "—").upper().replace("_", " ")),
                ("ACCURACY", f"{self.gesture_score * 100:.1f}%"), ("LOCKED ON", "●" if self.locked else "○"))
        rh = b.height() / 4
        for i, (k, v) in enumerate(rows):
            row = QRectF(lx, b.top() + i * rh, b.right() - lx, rh)
            p.setFont(font(9, QFont.Weight.Medium))
            p.setPen(TEXT)
            p.drawText(row, Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, k)
            p.setPen(GREEN if (k == "LOCKED ON" and self.locked) else TEXT)
            p.drawText(row, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, v)
        p.end()

    def mousePressEvent(self, e):
        if self.on_systems_click:
            self.on_systems_click()


class TopBar(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(34)
        self.status = "ONLINE"
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self.update)
        self._tmr.start(1000)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), BG)
        W, H = self.width(), self.height()
        p.setFont(font(10, QFont.Weight.Medium, 1.0))
        p.setPen(TEXT_DIM)
        p.drawText(QRectF(18, 0, 200, H), Qt.AlignmentFlag.AlignVCenter, VERSION)
        p.setPen(TEXT_DIM)
        p.drawText(QRectF(220, 0, 80, H), Qt.AlignmentFlag.AlignVCenter, "STATUS:")
        p.setPen(GREEN if self.status == "ONLINE" else AMBER)
        p.drawText(QRectF(276, 0, 120, H), Qt.AlignmentFlag.AlignVCenter, self.status)
        cx = W / 2
        half = max(0.0, min(240.0, (W - 820) / 2))
        p.setPen(QPen(EDGE_HI, 1))
        p.setBrush(CYAN)
        for x in ((cx - half, cx + half) if half > 40 else ()):
            p.drawEllipse(QPointF(x, H / 2), 3, 3)
        if half > 40:
            p.drawLine(QPointF(cx - half, H / 2), QPointF(cx + half, H / 2))
        t = time.localtime()
        p.setPen(TEXT_DIM)
        p.drawText(QRectF(W - 330, 0, 60, H), Qt.AlignmentFlag.AlignVCenter, "DATE:")
        p.setPen(TEXT)
        p.drawText(QRectF(W - 285, 0, 100, H), Qt.AlignmentFlag.AlignVCenter, time.strftime("%d/%m/%Y", t))
        p.setPen(TEXT_DIM)
        p.drawText(QRectF(W - 165, 0, 60, H), Qt.AlignmentFlag.AlignVCenter, "TIME:")
        p.setPen(TEXT)
        p.drawText(QRectF(W - 120, 0, 100, H), Qt.AlignmentFlag.AlignVCenter, time.strftime("%H:%M:%S", t))
        p.end()


DOCK_ITEMS = (
    ("log", "COMMUNICATIONS"), ("tasks", "TASKS"), ("browser", "BROWSER"),
    ("cad", "INVENTOR"), ("files", "FILES"), ("globe", "WEB"),
    ("chart", "ANALYSIS"), ("camera", "CAMERA"), ("music", "MUSIC"),
    ("tv", "SEND TO TV"), ("settings", "SETTINGS"), ("power", "SLEEP"),
)


def dock_icon(p: QPainter, kind: str, r: QRectF, col: QColor) -> None:
    c = r.center()
    s = r.width() / 2
    p.setPen(QPen(col, 1.6))
    p.setBrush(Qt.BrushStyle.NoBrush)
    if kind == "log":
        for i in range(3):
            p.drawLine(QPointF(c.x() - s * 0.6, c.y() - s * 0.4 + i * s * 0.4), QPointF(c.x() + s * 0.6, c.y() - s * 0.4 + i * s * 0.4))
    elif kind == "tasks":
        p.drawRect(QRectF(c.x() - s * 0.6, c.y() - s * 0.6, s * 1.2, s * 1.2))
        p.drawLine(QPointF(c.x() - s * 0.3, c.y()), QPointF(c.x() - s * 0.05, c.y() + s * 0.3))
        p.drawLine(QPointF(c.x() - s * 0.05, c.y() + s * 0.3), QPointF(c.x() + s * 0.35, c.y() - s * 0.3))
    elif kind == "browser" or kind == "globe":
        p.drawEllipse(c, s * 0.65, s * 0.65)
        p.drawEllipse(c, s * 0.28, s * 0.65)
        p.drawLine(QPointF(c.x() - s * 0.65, c.y()), QPointF(c.x() + s * 0.65, c.y()))
    elif kind == "cad":
        path = QPainterPath()
        path.moveTo(c.x(), c.y() - s * 0.7)
        path.lineTo(c.x() + s * 0.6, c.y() - s * 0.35)
        path.lineTo(c.x() + s * 0.6, c.y() + s * 0.35)
        path.lineTo(c.x(), c.y() + s * 0.7)
        path.lineTo(c.x() - s * 0.6, c.y() + s * 0.35)
        path.lineTo(c.x() - s * 0.6, c.y() - s * 0.35)
        path.closeSubpath()
        p.drawPath(path)
        p.drawLine(c, QPointF(c.x(), c.y() + s * 0.7))
        p.drawLine(c, QPointF(c.x() - s * 0.6, c.y() - s * 0.35))
        p.drawLine(c, QPointF(c.x() + s * 0.6, c.y() - s * 0.35))
    elif kind == "files":
        p.drawRect(QRectF(c.x() - s * 0.7, c.y() - s * 0.4, s * 1.4, s * 1.0))
        p.drawLine(QPointF(c.x() - s * 0.7, c.y() - s * 0.4), QPointF(c.x() - s * 0.3, c.y() - s * 0.65))
        p.drawLine(QPointF(c.x() - s * 0.3, c.y() - s * 0.65), QPointF(c.x(), c.y() - s * 0.4))
    elif kind == "chart":
        for i, h in enumerate((0.4, 0.9, 0.6, 1.2)):
            x = c.x() - s * 0.6 + i * s * 0.4
            p.drawLine(QPointF(x, c.y() + s * 0.6), QPointF(x, c.y() + s * 0.6 - h * s))
    elif kind == "camera":
        p.drawRect(QRectF(c.x() - s * 0.7, c.y() - s * 0.45, s * 1.4, s * 0.9))
        p.drawEllipse(c, s * 0.28, s * 0.28)
    elif kind == "music":
        p.drawEllipse(QPointF(c.x() - s * 0.35, c.y() + s * 0.45), s * 0.2, s * 0.15)
        p.drawLine(QPointF(c.x() - s * 0.15, c.y() + s * 0.45), QPointF(c.x() - s * 0.15, c.y() - s * 0.6))
        p.drawLine(QPointF(c.x() - s * 0.15, c.y() - s * 0.6), QPointF(c.x() + s * 0.5, c.y() - s * 0.4))
    elif kind == "tv":
        p.drawRect(QRectF(c.x() - s * 0.7, c.y() - s * 0.5, s * 1.4, s * 0.9))
        p.drawLine(QPointF(c.x() - s * 0.3, c.y() + s * 0.65), QPointF(c.x() + s * 0.3, c.y() + s * 0.65))
    elif kind == "settings":
        p.drawEllipse(c, s * 0.3, s * 0.3)
        for k in range(8):
            a = k * math.pi / 4
            p.drawLine(QPointF(c.x() + math.cos(a) * s * 0.45, c.y() + math.sin(a) * s * 0.45),
                       QPointF(c.x() + math.cos(a) * s * 0.7, c.y() + math.sin(a) * s * 0.7))
    elif kind == "power":
        p.drawArc(QRectF(c.x() - s * 0.6, c.y() - s * 0.6, s * 1.2, s * 1.2), 120 * 16, -300 * 16)
        p.drawLine(QPointF(c.x(), c.y() - s * 0.75), QPointF(c.x(), c.y() - s * 0.1))


class Dock(QWidget):
    activated = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(54)
        self.setMouseTracking(True)
        self.hover = -1
        self._since = 0.0
        self.dwell = 1.2
        self._fired = False
        self._tmr = QTimer(self)
        self._tmr.timeout.connect(self._dwell)
        self._tmr.start(50)

    def _rects(self) -> list:
        n = len(DOCK_ITEMS)
        size, gap = 34.0, 22.0
        total = n * size + (n - 1) * gap
        x0 = (self.width() - total) / 2
        return [QRectF(x0 + i * (size + gap), 10, size, size) for i in range(n)]

    def _index_at(self, pos) -> int:
        for i, r in enumerate(self._rects()):
            if r.adjusted(-8, -8, 8, 8).contains(QPointF(pos)):
                return i
        return -1

    def mouseMoveEvent(self, e):
        i = self._index_at(e.position())
        if i != self.hover:
            self.hover, self._since, self._fired = i, time.time(), False
            self.update()

    def leaveEvent(self, e):
        self.hover = -1
        self.update()

    def mousePressEvent(self, e):
        i = self._index_at(e.position())
        if i >= 0:
            self._fired = True
            self.activated.emit(DOCK_ITEMS[i][0])

    def _dwell(self) -> None:
        if self.hover >= 0 and not self._fired and time.time() - self._since > self.dwell:
            if getattr(self, "dwell_enabled", False):
                self._fired = True
                self.activated.emit(DOCK_ITEMS[self.hover][0])
        if self.hover >= 0:
            self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), BG)
        W = self.width()
        p.setPen(QPen(EDGE, 1))
        p.drawLine(QPointF(40, 27), QPointF(W - 40, 27))
        p.setBrush(CYAN)
        for x in (40, W - 40):
            p.drawEllipse(QPointF(x, 27), 3, 3)
        for i, (r, (kind, label)) in enumerate(zip(self._rects(), DOCK_ITEMS)):
            hot = i == self.hover
            p.setBrush(BG)
            p.setPen(QPen(CYAN_HI if hot else EDGE_HI, 1.4 if hot else 1))
            p.drawRect(r)
            if hot:
                glow = QRadialGradient(r.center(), r.width())
                glow.setColorAt(0, alpha(CYAN, 0.35))
                glow.setColorAt(1, alpha(CYAN, 0.0))
                p.fillRect(r.adjusted(-10, -10, 10, 10), QBrush(glow))
                if getattr(self, "dwell_enabled", False) and not self._fired:
                    k = min(1.0, (time.time() - self._since) / self.dwell)
                    p.setPen(QPen(CYAN_HI, 2))
                    p.drawArc(r.adjusted(-5, -5, 5, 5), 90 * 16, int(-360 * 16 * k))
            dock_icon(p, kind, r.adjusted(7, 7, -7, -7), CYAN_HI if hot else CYAN)
            if hot:
                p.setFont(font(8, QFont.Weight.DemiBold, 1.4))
                p.setPen(TEXT)
                p.drawText(QRectF(r.center().x() - 80, r.bottom() + 1, 160, 12), Qt.AlignmentFlag.AlignCenter, label)
        p.end()


class CommandCanvas(HudCanvas):
    """The centre of the command center: title, arc reactor, chips and status."""

    def __init__(self, face_path: str, assistant_name: str = "J.A.R.V.I.S", parent=None):
        super().__init__(face_path, assistant_name, parent)
        self.hud_style = "core"
        self._avatar = None
        self.t = telemetry()
        self.offset = QPointF(0, 0)
        self.scale_k = 1.0
        self.tasks_running = 0
        self.alerts = 0
        self.last_line = ""
        self._drag_from: Optional[QPointF] = None
        self._spin = 0.0

    def nudge(self, dx: float, dy: float) -> None:
        W, H = max(1, self.width()), max(1, self.height())
        self.offset = QPointF(max(-W * 0.35, min(W * 0.35, self.offset.x() + dx * W)),
                              max(-H * 0.3, min(H * 0.3, self.offset.y() + dy * H)))
        self.update()

    def zoom(self, k: float) -> None:
        self.scale_k = max(0.6, min(1.5, self.scale_k * k))
        self.update()

    def recenter(self) -> None:
        self.offset = QPointF(0, 0)
        self.scale_k = 1.0
        self.update()

    def mousePressEvent(self, e):
        self._drag_from = e.position()

    def mouseMoveEvent(self, e):
        if self._drag_from is not None:
            d = e.position() - self._drag_from
            self._drag_from = e.position()
            self.nudge(d.x() / max(1, self.width()), d.y() / max(1, self.height()))

    def mouseReleaseEvent(self, e):
        self._drag_from = None

    def mouseDoubleClickEvent(self, e):
        self.recenter()

    def wheelEvent(self, e):
        self.zoom(1.08 if e.angleDelta().y() > 0 else 1 / 1.08)

    def _state(self):
        if self.muted:
            return "MUTED", RED
        if self.speaking:
            return "SPEAKING", CYAN_HI
        if self.state in ("THINKING", "PROCESSING"):
            return self.state, AMBER
        if self.state == "LISTENING":
            return "LISTENING", GREEN
        return str(self.state), CYAN

    @staticmethod
    def _fit(p: QPainter, text: str, size: int, weight, spacing: float, width: float) -> None:
        from PyQt6.QtGui import QFontMetricsF

        while True:
            f = font(size, weight, spacing)
            if size <= 6 or QFontMetricsF(f).horizontalAdvance(text) <= width:
                p.setFont(f)
                return
            size -= 1

    def _chip(self, p: QPainter, r: QRectF, title: str, value: str, sub: str = "") -> None:
        p.setPen(QPen(EDGE_HI, 1))
        p.setBrush(PANEL)
        p.drawRect(r)
        p.setBrush(Qt.BrushStyle.NoBrush)
        inner = r.width() - 20
        self._fit(p, title, 9, QFont.Weight.Medium, 1.2, inner)
        p.setPen(TEXT_DIM)
        p.drawText(r.adjusted(12, 8, -8, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, title)
        self._fit(p, value, 20 if len(value) < 8 else 15, QFont.Weight.DemiBold, 0.5, inner)
        p.setPen(TEXT)
        p.drawText(r.adjusted(12, 24, -8, 0), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop, value)
        if sub:
            self._fit(p, sub, 8, QFont.Weight.Medium, 1.2, inner)
            p.setPen(TEXT_DIM)
            p.drawText(r.adjusted(12, 0, -8, -8), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignBottom, sub)

    def _arc_reactor(self, p: QPainter, c: QPointF, R: float, col: QColor) -> None:
        amp = self._amp_disp
        spin = self._spin
        halo = QRadialGradient(c, R * 1.3)
        halo.setColorAt(0.0, alpha(CYAN, 0.22 + amp * 0.15))
        halo.setColorAt(0.6, alpha(CYAN, 0.06))
        halo.setColorAt(1.0, alpha(CYAN, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(halo))
        p.drawEllipse(c, R * 1.3, R * 1.3)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(alpha(CYAN, 0.75), 2.2))
        p.drawEllipse(c, R, R)
        p.setPen(QPen(alpha(CYAN, 0.35), 1))
        p.drawEllipse(c, R * 1.06, R * 1.06)
        for k in range(120):
            a = math.radians(k * 3 + spin * 0.3)
            r0 = R * (0.935 if k % 5 else 0.9)
            p.setPen(QPen(alpha(CYAN, 0.5 if k % 5 else 0.85), 1))
            p.drawLine(QPointF(c.x() + math.cos(a) * r0, c.y() + math.sin(a) * r0),
                       QPointF(c.x() + math.cos(a) * R * 0.97, c.y() + math.sin(a) * R * 0.97))
        for ang in (0, 90, 180, 270):
            a = math.radians(ang - 90)
            p.setBrush(CYAN_HI)
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QPointF(c.x() + math.cos(a) * R * 1.06, c.y() + math.sin(a) * R * 1.06), 4, 4)
            p.drawEllipse(QPointF(c.x() + math.cos(a) * R * 1.2, c.y() + math.sin(a) * R * 1.2), 3, 3)
        p.setBrush(Qt.BrushStyle.NoBrush)
        top = QPointF(c.x(), c.y() - R * 1.2)
        p.setPen(QPen(CYAN_HI, 1.4))
        p.drawEllipse(top, 9, 9)
        p.drawEllipse(top, 4, 4)
        for i, (start, span, rr, w, a_) in enumerate(((20, 70, 0.82, 10, 0.9), (200, 55, 0.82, 10, 0.7),
                                                      (110, 40, 0.78, 4, 0.6), (300, 35, 0.78, 4, 0.6))):
            pen = QPen(alpha(CYAN, a_), w)
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            rot = spin * (1 if i % 2 else -0.6)
            p.drawArc(QRectF(c.x() - R * rr, c.y() - R * rr, 2 * R * rr, 2 * R * rr),
                      int((start + rot) * 16), int(span * 16))
        dash = QPen(alpha(CYAN, 0.6), 6)
        dash.setDashPattern([0.6, 0.5])
        dash.setCapStyle(Qt.PenCapStyle.FlatCap)
        p.setPen(dash)
        p.drawArc(QRectF(c.x() - R * 0.72, c.y() - R * 0.72, R * 1.44, R * 1.44), int(spin * 16), 360 * 16)
        p.setPen(QPen(alpha(CYAN, 0.5), 1.2))
        p.drawEllipse(c, R * 0.64, R * 0.64)
        n = 10
        r_in, r_out = R * 0.36, R * 0.56
        rm = (r_in + r_out) / 2
        ring = QRectF(c.x() - rm, c.y() - rm, 2 * rm, 2 * rm)
        g = QRadialGradient(c, r_out)
        g.setColorAt(r_in / r_out, alpha(CYAN_HI, 0.7 + amp * 0.3))
        g.setColorAt(1.0, alpha(CYAN, 0.35))
        for k in range(n):
            a0 = k * 360 / n + spin * 0.5
            seg = QPen(QBrush(g), r_out - r_in)
            seg.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(seg)
            p.drawArc(ring, int((a0 + 5) * 16), int((360 / n - 10) * 16))
            p.setPen(QPen(alpha(CYAN_HI, 0.9), 1))
            for rr in (r_in, r_out):
                p.drawArc(QRectF(c.x() - rr, c.y() - rr, 2 * rr, 2 * rr),
                          int((a0 + 5) * 16), int((360 / n - 10) * 16))
        p.setPen(QPen(alpha(CYAN, 0.6), 1))
        p.drawEllipse(c, R * 0.3, R * 0.3)
        p.drawEllipse(c, R * 0.22, R * 0.22)
        for k in range(12):
            a = math.radians(k * 30 + spin)
            p.drawLine(QPointF(c.x() + math.cos(a) * R * 0.22, c.y() + math.sin(a) * R * 0.22),
                       QPointF(c.x() + math.cos(a) * R * 0.3, c.y() + math.sin(a) * R * 0.3))
        core = R * (0.2 + 0.05 * amp + 0.01 * math.sin(self._tick * 0.08))
        glow = QRadialGradient(c, core * 2.4)
        glow.setColorAt(0.0, QColor(255, 255, 255, 255))
        glow.setColorAt(0.25, alpha(CYAN_HI, 0.95))
        glow.setColorAt(0.6, alpha(col, 0.35))
        glow.setColorAt(1.0, alpha(col, 0.0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(c, core * 2.4, core * 2.4)
        p.setBrush(Qt.BrushStyle.NoBrush)

    def _hologram(self, p: QPainter, cx: float, top: float, h: float) -> None:
        base = QPointF(cx, top + h + 8)
        for k, a in ((1.0, 0.7), (0.7, 0.45), (0.4, 0.3)):
            p.setPen(QPen(alpha(CYAN, a), 1.4))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(base, h * 0.26 * k, h * 0.06 * k)
        beam = QLinearGradient(0, base.y(), 0, top)
        beam.setColorAt(0.0, alpha(CYAN, 0.22))
        beam.setColorAt(1.0, alpha(CYAN, 0.0))
        cone = QPainterPath()
        cone.moveTo(cx - h * 0.24, base.y())
        cone.lineTo(cx + h * 0.24, base.y())
        cone.lineTo(cx + h * 0.14, top)
        cone.lineTo(cx - h * 0.14, top)
        cone.closeSubpath()
        p.fillPath(cone, QBrush(beam))
        humanoid(p, cx, top + 4, h * 0.95, CYAN_HI)

    def _globe(self, p: QPainter, c: QPointF, r: float) -> None:
        g = QRadialGradient(QPointF(c.x() - r * 0.3, c.y() - r * 0.3), r * 1.3)
        g.setColorAt(0, alpha(CYAN_HI, 0.45))
        g.setColorAt(1, alpha(CYAN, 0.05))
        p.setBrush(QBrush(g))
        p.setPen(QPen(alpha(CYAN, 0.7), 1))
        p.drawEllipse(c, r, r)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(alpha(CYAN, 0.35), 0.8))
        for k in range(1, 4):
            w = r * math.cos(math.radians(self._spin * 2 + k * 45))
            p.drawEllipse(c, abs(w), r)
        for k in (-0.5, 0.0, 0.5):
            y = c.y() + k * r
            hw = math.sqrt(max(0.0, r * r - (k * r) ** 2))
            p.drawLine(QPointF(c.x() - hw, y), QPointF(c.x() + hw, y))

    def paintEvent(self, _):
        p = QPainter(self)
        if not p.isActive():
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        W, H = self.width(), self.height()
        p.fillRect(self.rect(), BG)
        p.setPen(QPen(QColor(10, 30, 45), 0.6))
        for x in range(0, W, 40):
            p.drawLine(QPointF(x, 0), QPointF(x, H))
        for y in range(0, H, 40):
            p.drawLine(QPointF(0, y), QPointF(W, y))
        self._spin = (self._spin + (1.6 if self.speaking else 0.6)) % 360
        txt, col = self._state()
        cx = W / 2

        p.setFont(font(max(28, int(H * 0.075)), QFont.Weight.Bold, 6))
        p.setPen(CYAN)
        title_h = H * 0.1
        p.drawText(QRectF(0, 6, W, title_h), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignVCenter, "JARVIS")
        p.setFont(font(9, QFont.Weight.Medium, 2.2))
        p.setPen(TEXT_DIM)
        p.drawText(QRectF(0, 6 + title_h, W, 16), Qt.AlignmentFlag.AlignHCenter,
                   "JUST A RATHER VERY INTELLIGENT SYSTEM")

        status_h = 86.0
        band_top = title_h + 34
        band_bottom = H - status_h - 18
        R = min(W * 0.27, (band_bottom - band_top) / 2.5) * self.scale_k
        c = QPointF(cx + self.offset.x(), (band_top + band_bottom) / 2 + self.offset.y())
        self._arc_reactor(p, c, R, col)

        chip_w, chip_h = max(128.0, min(170.0, W * 0.17)), 68.0
        lx, rx = 14.0, W - 14.0 - chip_w
        t = self.t
        power = t.battery if t.battery is not None else 100.0
        self._chip(p, QRectF(lx, band_top, chip_w, chip_h), "POWER LEVEL", f"{power:.0f}%",
                   "CHARGING" if t.plugged else "ON BATTERY")
        self._chip(p, QRectF(lx, band_top + chip_h + 8, chip_w, chip_h), "CPU LOAD", f"{t.cpu:.0f}%",
                   "STABLE" if t.cpu < 80 else "HIGH")
        self._chip(p, QRectF(rx, band_top, chip_w, chip_h * 0.85), "SYSTEM UPTIME", t.uptime)
        self._chip(p, QRectF(rx, band_top + chip_h * 0.85 + 6, chip_w, chip_h * 0.85), "ACTIVE PROCESSES", str(t.processes))
        self._chip(p, QRectF(rx, band_top + 2 * (chip_h * 0.85 + 6), chip_w, chip_h * 0.85), "TASKS RUNNING", str(self.tasks_running))

        gr = min(46.0, W * 0.05)
        self._globe(p, QPointF(lx + gr + 6, band_bottom - gr), gr)
        fig_top = band_top + 2 * chip_h + 24
        fig_h = band_bottom - 2 * gr - fig_top - 26
        if fig_h > 90:
            h = min(fig_h, 190.0)
            self._hologram(p, lx + chip_w / 2, fig_top + (fig_h - h) / 2, h)

        box = QRectF(cx - min(W * 0.2, 190), H - status_h - 8, min(W * 0.4, 380), status_h)
        p.setPen(QPen(EDGE_HI, 1))
        p.setBrush(PANEL)
        p.drawRect(box)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setFont(font(10, QFont.Weight.Medium, 1.6))
        p.setPen(TEXT_DIM)
        p.drawText(box.adjusted(0, 8, 0, 0), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, "SYSTEM STATUS")
        p.setFont(font(15, QFont.Weight.DemiBold, 1.6))
        p.setPen(col)
        main_line = "ALL SYSTEMS OPERATIONAL" if txt in ("ONLINE", "READY", "IDLE", "INITIALISING") else txt
        p.drawText(box.adjusted(0, 26, 0, 0), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop, main_line)
        segs = 30
        sw = (box.width() - 60) / segs
        lit = int(segs * (0.35 + 0.65 * min(1.0, self._amp_disp * 1.6))) if (self.speaking or self._amp_disp > 0.05) else segs
        for i in range(segs):
            r = QRectF(box.left() + 30 + i * sw, box.bottom() - 22, sw - 3, 10)
            p.fillRect(r, alpha(col, 0.9 if i < lit else 0.18))

        if self.last_line:
            lb = QRectF(box.right() + 24, box.top() + 8, min(240.0, W - box.right() - 40), status_h - 16)
            chips_bottom = band_top + 3 * (chip_h * 0.85 + 6)
            if lb.width() > 80 and lb.top() > chips_bottom + 6:
                p.setPen(QPen(EDGE, 1))
                p.setBrush(PANEL)
                p.drawRect(lb)
                p.setFont(font(8, QFont.Weight.Normal, 0.8))
                p.setPen(TEXT_DIM)
                p.drawText(lb.adjusted(8, 6, -8, -6), Qt.TextFlag.TextWordWrap, self.last_line[-220:])
        p.end()

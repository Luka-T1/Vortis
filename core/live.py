from __future__ import annotations

import html
import math
import re
import threading
import time
from collections import deque
from pathlib import Path
from typing import Callable

import numpy as np

from core import safe_expr
from core.charts import GRID, PALETTE, TEXT

W, H = 900, 360
LEFT, RIGHT, TOP, BOTTOM = 56, 18, 16, 30
NUMBER = re.compile(r"-?\d+(?:[.,]\d+)?(?:[eE][-+]?\d+)?")
SOURCES = "cpu, ram, net, disk, battery, expr:<formula of t>, file:<path of a text or csv file>"


class Feed:
    def __init__(self, spec: str):
        spec = str(spec or "").strip()
        kind, _, arg = spec.partition(":")
        self.kind = kind.lower().strip()
        self.arg = arg.strip()
        self.last_io = None
        self.names: list[str] = []
        self.fns: list = []
        self.unit = ""
        if self.kind == "expr":
            parts = [p for p in re.split(r"[;|]", self.arg) if p.strip()][:4]
            self.fns = [safe_expr.compile_expr(p, ("t",)) for p in parts]
            self.names = [p.strip() for p in parts]
        elif self.kind == "file":
            self.path = Path(self.arg).expanduser()
            if not self.path.is_file():
                raise ValueError("that file does not exist")
        elif self.kind in ("cpu", "ram", "net", "disk", "battery"):
            import psutil

            self.psutil = psutil
            psutil.cpu_percent(None)
            self.names = {"cpu": ["CPU %"], "ram": ["RAM %"], "net": ["Down KB/s", "Up KB/s"],
                          "disk": ["Read MB/s", "Write MB/s"], "battery": ["Battery %"]}[self.kind]
            self.unit = "%" if self.kind in ("cpu", "ram", "battery") else ""
        else:
            raise ValueError(f"unknown source; use {SOURCES}")

    def read(self, t: float) -> dict[str, float]:
        k = self.kind
        if k == "expr":
            return {n: f(t=t) for n, f in zip(self.names, self.fns)}
        if k == "file":
            with self.path.open("rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 4096))
                lines = f.read().decode("utf-8", "replace").strip().splitlines()
            nums = [float(x.replace(",", ".")) for x in NUMBER.findall(lines[-1] if lines else "")]
            if not nums:
                raise ValueError("no numbers on the last line")
            if not self.names:
                self.names = [f"col {i + 1}" for i in range(min(4, len(nums)))]
            return dict(zip(self.names, nums))
        ps = self.psutil
        if k == "cpu":
            return {"CPU %": ps.cpu_percent(None)}
        if k == "ram":
            return {"RAM %": ps.virtual_memory().percent}
        if k == "battery":
            b = ps.sensors_battery()
            return {"Battery %": float(b.percent) if b else 0.0}
        now = time.monotonic()
        cur = ps.net_io_counters() if k == "net" else ps.disk_io_counters()
        prev, self.last_io = self.last_io, (now, cur)
        if prev is None:
            return {n: 0.0 for n in self.names}
        dt = max(1e-3, now - prev[0])
        a, b = (cur.bytes_recv - prev[1].bytes_recv, cur.bytes_sent - prev[1].bytes_sent) if k == "net" \
            else (cur.read_bytes - prev[1].read_bytes, cur.write_bytes - prev[1].write_bytes)
        scale = 1024.0 if k == "net" else 1048576.0
        return {self.names[0]: a / dt / scale, self.names[1]: b / dt / scale}


def analyze(ts, ys, ma_n: int = 10) -> dict:
    t = np.asarray(ts, dtype=float)
    y = np.asarray(ys, dtype=float)
    n = len(y)
    out = {"n": n, "last": float(y[-1]) if n else 0.0, "min": 0.0, "max": 0.0, "mean": 0.0, "std": 0.0,
           "slope": 0.0, "forecast": None, "ma": [], "anomalies": [], "period": None}
    if n == 0:
        return out
    out.update(min=float(y.min()), max=float(y.max()), mean=float(y.mean()), std=float(y.std()))
    if n >= 5:
        k = min(n, 30)
        out["slope"] = float(np.polyfit(t[-k:], y[-k:], 1)[0])
        out["forecast"] = out["last"] + out["slope"] * 10.0
    kernel = np.ones(min(ma_n, n)) / min(ma_n, n)
    out["ma"] = np.convolve(y, kernel, mode="valid").tolist()
    floor = 0.02 * (out["max"] - out["min"])
    for i in range(12, n):
        steps = np.diff(y[max(0, i - 20):i])
        mid = float(np.median(steps))
        scale = max(1.4826 * float(np.median(np.abs(steps - mid))), floor, 1e-9)
        if abs(y[i] - y[i - 1] - mid) > 6.0 * scale:
            out["anomalies"].append(i)
    if n >= 48:
        dt = float(np.median(np.diff(t)))
        if dt > 0:
            z = y - np.polyval(np.polyfit(t, y, 1), t)
            power = np.abs(np.fft.rfft(z * np.hanning(n))) ** 2
            idx = int(np.argmax(power[1:])) + 1
            if power[idx] > 8.0 * (float(np.median(power[1:])) + 1e-12) and idx >= 2:
                out["period"] = 1.0 / (idx / (n * dt))
    return out


def trend(a: dict, span: float) -> str:
    if a["n"] < 5 or a["std"] < 1e-9:
        return "steady"
    moved = a["slope"] * span
    if abs(moved) < 0.5 * a["std"]:
        return "steady"
    return "rising" if moved > 0 else "falling"


def sentence(name: str, a: dict, span: float) -> str:
    s = (f"{name}: {a['last']:.1f} now, {trend(a, span)} ({a['slope']:+.2f} per second), "
         f"range {a['min']:.1f} to {a['max']:.1f}, mean {a['mean']:.1f}")
    if a["period"]:
        s += f", repeating about every {a['period']:.1f} seconds"
    if a["anomalies"]:
        s += f", {len(a['anomalies'])} sudden jump{'s' if len(a['anomalies']) > 1 else ''}"
    return s


def _nice(lo: float, hi: float) -> tuple[float, float]:
    if hi - lo < 1e-9:
        lo, hi = lo - 1.0, hi + 1.0
    pad = (hi - lo) * 0.08
    return lo - pad, hi + pad


def svg(title: str, t, series: dict, stats: dict, analysis: bool, interval: float) -> str:
    t = list(t)
    t1 = t[-1] if t else 1.0
    span = max(5.0, t[-1] - t[0]) if len(t) > 1 else 5.0
    future = span * 0.12 if analysis else 0.0
    t0 = t1 - span
    lo = min((min(v) for v in series.values() if v), default=0.0)
    hi = max((max(v) for v in series.values() if v), default=1.0)
    if analysis:
        for a in stats.values():
            if a["forecast"] is not None:
                lo, hi = min(lo, a["forecast"]), max(hi, a["forecast"])
    lo, hi = _nice(lo, hi)
    pw, ph = W - LEFT - RIGHT, H - TOP - BOTTOM

    def X(v):
        return LEFT + (v - t0) / (span + future) * pw

    def Y(v):
        return TOP + (1 - (v - lo) / (hi - lo)) * ph

    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" style="display:block;max-width:100%" '
         f'font-family="JetBrains Mono,Consolas,monospace" font-size="11">']
    for i in range(5):
        v = lo + (hi - lo) * i / 4
        y = Y(v)
        o.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>'
                 f'<text x="{LEFT - 6}" y="{y + 4:.1f}" fill="{TEXT}" text-anchor="end">{v:.3g}</text>')
    for i in range(5):
        sec = -span * (4 - i) / 4
        x = X(t1 + sec)
        o.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{TOP}" y2="{TOP + ph}" stroke="{GRID}" opacity=".5"/>'
                 f'<text x="{x:.1f}" y="{H - 10}" fill="{TEXT}" text-anchor="middle">'
                 f'{"now" if i == 4 else f"{sec:.0f}s"}</text>')
    for idx, (name, vals) in enumerate(series.items()):
        color = PALETTE[idx % len(PALETTE)]
        pts = [(X(a), Y(b)) for a, b in zip(t, vals)]
        if not pts:
            continue
        line = "M" + " L".join(f"{x:.1f},{y:.1f}" for x, y in pts)
        if idx == 0 and len(pts) > 1:
            o.append(f'<path d="{line} L{pts[-1][0]:.1f},{TOP + ph} L{pts[0][0]:.1f},{TOP + ph} Z" '
                     f'fill="{color}" opacity=".10"/>')
        o.append(f'<path d="{line}" fill="none" stroke="{color}" stroke-width="2" stroke-linejoin="round"/>')
        a = stats.get(name)
        if analysis and a:
            ma = a["ma"]
            if len(ma) > 1:
                off = len(vals) - len(ma)
                mp = "M" + " L".join(f"{X(t[off + i]):.1f},{Y(v):.1f}" for i, v in enumerate(ma))
                o.append(f'<path d="{mp}" fill="none" stroke="{color}" stroke-width="1.2" '
                         f'stroke-dasharray="5 4" opacity=".7"/>')
            if a["forecast"] is not None:
                o.append(f'<line x1="{pts[-1][0]:.1f}" y1="{pts[-1][1]:.1f}" x2="{X(t1 + future):.1f}" '
                         f'y2="{Y(a["forecast"]):.1f}" stroke="{color}" stroke-width="2" '
                         f'stroke-dasharray="2 5" opacity=".8"/>')
            for i in a["anomalies"][-6:]:
                o.append(f'<circle cx="{X(t[i]):.1f}" cy="{Y(vals[i]):.1f}" r="5" fill="none" '
                         f'stroke="#ff4d6d" stroke-width="2"/>')
        o.append(f'<circle cx="{pts[-1][0]:.1f}" cy="{pts[-1][1]:.1f}" r="3.5" fill="{color}"/>')
    o.append("</svg>")
    head = (f'<div style="display:flex;align-items:center;gap:8px;margin:0 0 6px;color:{TEXT}">'
            f'<span style="width:9px;height:9px;border-radius:50%;background:#ff4d6d"></span>'
            f'<b style="letter-spacing:.08em">{html.escape(title)}</b>'
            f'<span style="opacity:.6">updates every {interval:g} s</span></div>')
    cards = []
    for idx, name in enumerate(series):
        a = stats.get(name)
        if not a:
            continue
        color = PALETTE[idx % len(PALETTE)]
        cards.append(
            f'<div style="flex:1;min-width:120px;border-left:3px solid {color};padding:2px 10px">'
            f'<div style="opacity:.7;font-size:12px">{html.escape(name)}</div>'
            f'<div style="font-size:26px;color:{color}">{a["last"]:.4g}</div>'
            f'<div style="opacity:.7;font-size:11px">{trend(a, span)} · min {a["min"]:.3g} · '
            f'max {a["max"]:.3g} · mean {a["mean"]:.3g}</div></div>')
    notes = ""
    if analysis:
        lines = [html.escape(sentence(n, a, span)) for n, a in stats.items()]
        notes = ('<div style="margin-top:8px;font-size:12px;line-height:1.5;opacity:.85">'
                 + "<br>".join(lines) + "</div>")
    return (f'<div style="color:{TEXT}">{head}{"".join(o)}'
            f'<div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:8px">{"".join(cards)}</div>{notes}</div>')


class Live:
    def __init__(self, spec: str, title: str = "", interval: float = 1.0, window: int = 90,
                 duration: float = 900.0, analysis: bool = True,
                 publish: Callable[[str, str], None] | None = None,
                 visible: Callable[[], bool] | None = None):
        self.feed = Feed(spec)
        self.spec = spec
        self.title = title or spec
        self.interval = max(0.25, min(10.0, float(interval or 1.0)))
        self.window = max(20, min(600, int(window or 90)))
        self.duration = max(10.0, min(3600.0, float(duration or 900.0)))
        self.analysis = analysis
        self.publish = publish
        self.visible = visible or (lambda: True)
        self.t: deque = deque(maxlen=self.window)
        self.v: dict[str, deque] = {}
        self.stop_flag = threading.Event()
        self.thread: threading.Thread | None = None
        self.errors = 0

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, daemon=True, name="live-plot")
        self.thread.start()

    def stop(self) -> None:
        self.stop_flag.set()

    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive() and not self.stop_flag.is_set())

    def tick(self, t: float) -> None:
        vals = self.feed.read(t)
        self.t.append(t)
        for name, value in vals.items():
            if not math.isfinite(value):
                value = self.v[name][-1] if self.v.get(name) else 0.0
            self.v.setdefault(name, deque(maxlen=self.window)).append(float(value))

    def stats(self) -> dict:
        t = list(self.t)
        return {n: analyze(t[-len(v):], list(v)) for n, v in self.v.items() if v}

    def render(self) -> str:
        t = list(self.t)
        series = {n: list(v) for n, v in self.v.items()}
        return svg(self.title, t, series, self.stats() if self.analysis else {}, self.analysis, self.interval)

    def report(self) -> str:
        if not self.t:
            return "The live chart has no data yet."
        span = max(5.0, self.t[-1] - self.t[0])
        return " ".join(sentence(n, a, span) + "." for n, a in self.stats().items())

    def _loop(self) -> None:
        began = time.monotonic()
        nxt = began
        while not self.stop_flag.is_set() and time.monotonic() - began < self.duration:
            try:
                self.tick(time.monotonic() - began)
                self.errors = 0
                if self.publish and self.visible():
                    self.publish(self.title, self.render())
            except Exception as e:
                self.errors += 1
                if self.errors >= 5:
                    print(f"[Live] stopped: {e}")
                    break
            nxt += self.interval
            self.stop_flag.wait(max(0.0, nxt - time.monotonic()))
        self.stop_flag.set()


_current: Live | None = None


def current() -> Live | None:
    return _current if _current and _current.running else None


def begin(live: Live) -> Live:
    global _current
    if _current:
        _current.stop()
    _current = live
    live.start()
    return live

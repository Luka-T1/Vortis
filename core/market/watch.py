from __future__ import annotations

import html
import threading
import time
from dataclasses import dataclass, field
from typing import Callable

import numpy as np
import requests

from core.charts import GRID, PALETTE, TEXT
from core.market.kit import MarketError

YAHOO_HOSTS = ("query2.finance.yahoo.com", "query1.finance.yahoo.com")
ALPACA_DATA = "https://data.alpaca.markets"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Vortis/1.0"
UP, DOWN, WARN = "#3dff9a", "#ff4d6d", "#ffe066"
W, H = 900, 430
LEFT, RIGHT, TOP = 58, 64, 14
PRICE_H, VOL_H, RSI_H, GAP = 250, 52, 56, 12
MAX_TICKERS = 4


@dataclass
class Series:
    symbol: str
    name: str = ""
    t: list = field(default_factory=list)
    o: list = field(default_factory=list)
    h: list = field(default_factory=list)
    l: list = field(default_factory=list)
    c: list = field(default_factory=list)
    v: list = field(default_factory=list)
    price: float = 0.0
    prev_close: float = 0.0
    day_high: float = 0.0
    day_low: float = 0.0
    market_time: int = 0
    open_now: bool = False
    source: str = "yahoo"


def parse_chart(data: dict, symbol: str = "") -> Series:
    chart = (data or {}).get("chart") or {}
    if chart.get("error"):
        err = chart["error"]
        raise MarketError(f"{symbol or 'symbol'}: {err.get('description') or err.get('code') or err}")
    result = (chart.get("result") or [None])[0]
    if not result:
        raise MarketError(f"no chart data for {symbol}")
    meta = result.get("meta") or {}
    quote = ((result.get("indicators") or {}).get("quote") or [{}])[0]
    s = Series(symbol=str(meta.get("symbol") or symbol).upper(),
               name=str(meta.get("shortName") or meta.get("longName") or ""))
    cols = [quote.get(k) or [] for k in ("open", "high", "low", "close", "volume")]
    for i, ts in enumerate(result.get("timestamp") or []):
        row = [col[i] if i < len(col) else None for col in cols]
        c = row[3]
        if c is None:
            continue
        o, hi, lo = (float(x if x is not None else c) for x in row[:3])
        c, vol = float(c), float(row[4] or 0.0)
        s.t.append(int(ts))
        s.o.append(o)
        s.h.append(hi)
        s.l.append(lo)
        s.c.append(c)
        s.v.append(vol)
    s.price = float(meta.get("regularMarketPrice") or (s.c[-1] if s.c else 0.0))
    s.prev_close = float(meta.get("previousClose") or meta.get("chartPreviousClose") or 0.0)
    s.day_high = float(meta.get("regularMarketDayHigh") or (max(s.h) if s.h else s.price))
    s.day_low = float(meta.get("regularMarketDayLow") or (min(s.l) if s.l else s.price))
    s.market_time = int(meta.get("regularMarketTime") or (s.t[-1] if s.t else 0))
    period = ((meta.get("currentTradingPeriod") or {}).get("regular") or {})
    now = time.time()
    s.open_now = bool(period) and float(period.get("start", 0)) <= now < float(period.get("end", 0))
    return s


class Source:
    def __init__(self, session: requests.Session | None = None, alpaca_keys: tuple[str, str] | None = None):
        self.http = session or requests.Session()
        self.alpaca = alpaca_keys
        self.backoff_until = 0.0

    def chart(self, symbol: str, interval: str = "1m", span: str = "1d") -> Series:
        if time.monotonic() < self.backoff_until:
            raise MarketError("Yahoo asked to slow down; waiting")
        last = ""
        for host in YAHOO_HOSTS:
            url = f"https://{host}/v8/finance/chart/{symbol.upper().replace('.', '-')}"
            try:
                r = self.http.get(url, params={"range": span, "interval": interval, "includePrePost": "false"},
                                  headers={"User-Agent": UA}, timeout=10)
            except requests.RequestException as e:
                last = str(e)
                continue
            if r.status_code == 429:
                self.backoff_until = time.monotonic() + 30.0
                last = "HTTP 429"
                continue
            if r.status_code >= 500:
                last = f"HTTP {r.status_code}"
                continue
            try:
                return parse_chart(r.json(), symbol)
            except ValueError:
                last = "not JSON"
        raise MarketError(f"{symbol}: Yahoo did not answer ({last})")

    def last_trade(self, symbol: str) -> float | None:
        if not self.alpaca:
            return None
        key, secret = self.alpaca
        try:
            r = self.http.get(f"{ALPACA_DATA}/v2/stocks/{symbol.upper()}/trades/latest", params={"feed": "iex"},
                              headers={"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}, timeout=6)
            if r.status_code >= 400:
                return None
            p = float(((r.json() or {}).get("trade") or {}).get("p") or 0.0)
            return p or None
        except (requests.RequestException, ValueError, TypeError):
            return None

    def series(self, symbol: str) -> Series:
        s = self.chart(symbol)
        p = self.last_trade(symbol) if s.open_now else None
        if p:
            s.price, s.source = p, "alpaca iex"
            if s.c:
                s.c[-1] = p
                s.h[-1] = max(s.h[-1], p)
                s.l[-1] = min(s.l[-1], p)
        return s


def ema(values, n: int) -> np.ndarray:
    y = np.asarray(values, dtype=float)
    if y.size == 0:
        return y
    a = 2.0 / (n + 1.0)
    out = np.empty_like(y)
    out[0] = y[0]
    for i in range(1, y.size):
        out[i] = a * y[i] + (1 - a) * out[i - 1]
    return out


def rsi(values, n: int = 14) -> np.ndarray:
    y = np.asarray(values, dtype=float)
    out = np.full(y.size, np.nan)
    if y.size <= n:
        return out
    d = np.diff(y)
    up = np.where(d > 0, d, 0.0)
    dn = np.where(d < 0, -d, 0.0)
    au, ad = up[:n].mean(), dn[:n].mean()
    for i in range(n, y.size):
        if i > n:
            au = (au * (n - 1) + up[i - 1]) / n
            ad = (ad * (n - 1) + dn[i - 1]) / n
        out[i] = 100.0 if ad == 0 else 100.0 - 100.0 / (1.0 + au / ad)
    return out


def vwap(h, l, c, v) -> np.ndarray:
    tp = (np.asarray(h, float) + np.asarray(l, float) + np.asarray(c, float)) / 3.0
    vol = np.asarray(v, float)
    cum = np.cumsum(vol)
    with np.errstate(invalid="ignore", divide="ignore"):
        out = np.cumsum(tp * vol) / cum
    return np.where(cum > 0, out, tp)


def analyze(s: Series) -> dict:
    a = {"symbol": s.symbol, "price": s.price, "change": 0.0, "change_pct": 0.0, "vwap": None,
         "ema_fast": None, "ema_slow": None, "rsi": None, "vol_ratio": None, "signals": [],
         "slope": 0.0, "bars": len(s.c), "open": s.open_now}
    if s.prev_close:
        a["change"] = s.price - s.prev_close
        a["change_pct"] = 100.0 * a["change"] / s.prev_close
    if not s.c:
        return a
    c = np.asarray(s.c, float)
    vw = vwap(s.h, s.l, s.c, s.v)
    ef, es = ema(c, 9), ema(c, 21)
    r = rsi(c)
    a.update(vwap=float(vw[-1]), ema_fast=float(ef[-1]), ema_slow=float(es[-1]),
             rsi=None if np.isnan(r[-1]) else float(r[-1]))
    k = min(c.size, 15)
    if k >= 3:
        a["slope"] = float(np.polyfit(np.arange(k), c[-k:], 1)[0])
    vols = np.asarray(s.v, float)
    if vols.size >= 21 and vols[-21:-1].mean() > 0:
        last_vol = vols[-1] if vols[-1] > 0 else vols[-2]
        a["vol_ratio"] = float(last_vol / vols[-21:-1].mean())
    sig = a["signals"]
    sig.append(("above" if s.price >= a["vwap"] else "below") + " VWAP")
    if c.size >= 22:
        now_up, before_up = ef[-1] > es[-1], ef[-6] > es[-6]
        if now_up != before_up:
            sig.append("EMA 9 crossed " + ("above" if now_up else "below") + " EMA 21")
        else:
            sig.append("EMA 9 " + ("above" if now_up else "below") + " EMA 21")
    if a["rsi"] is not None:
        if a["rsi"] >= 70:
            sig.append(f"RSI {a['rsi']:.0f} overbought")
        elif a["rsi"] <= 30:
            sig.append(f"RSI {a['rsi']:.0f} oversold")
    if a["vol_ratio"] and a["vol_ratio"] >= 2.5:
        sig.append(f"volume spike x{a['vol_ratio']:.1f}")
    if s.day_high and s.price >= s.day_high * 0.999:
        sig.append("at the day high")
    elif s.day_low and s.price <= s.day_low * 1.001:
        sig.append("at the day low")
    return a


def sentence(s: Series, a: dict) -> str:
    out = (f"{s.symbol} {s.price:.2f} ({a['change_pct']:+.2f}% today)"
           + ("" if s.open_now else ", market closed"))
    if a["signals"]:
        out += ": " + ", ".join(a["signals"])
    return out


def _fmt(v: float) -> str:
    return f"{v:,.2f}" if abs(v) < 10000 else f"{v:,.0f}"


def _clock(ts: int) -> str:
    return time.strftime("%H:%M", time.localtime(ts))


def svg(s: Series, a: dict, position: dict | None = None, levels: dict | None = None) -> str:
    n = len(s.c)
    pw = W - LEFT - RIGHT
    o = [f'<svg viewBox="0 0 {W} {H}" width="100%" style="display:block;max-width:100%" '
         f'font-family="JetBrains Mono,Consolas,monospace" font-size="11">']
    if n == 0:
        o.append(f'<text x="{W / 2}" y="{H / 2}" fill="{TEXT}" text-anchor="middle">no bars yet</text></svg>')
        return "".join(o)
    lo, hi = min(s.l), max(s.h)
    extra = [a.get("vwap")] + [x for x in (levels or {}).values() if isinstance(x, (int, float))]
    if position and position.get("avg"):
        extra.append(position["avg"])
    for x in extra:
        if x:
            lo, hi = min(lo, x), max(hi, x)
    pad = max((hi - lo) * 0.06, hi * 1e-4)
    lo, hi = lo - pad, hi + pad
    step = pw / max(n, 1)
    bw = max(1.0, min(9.0, step * 0.7))

    def X(i):
        return LEFT + step * (i + 0.5)

    def Y(p):
        return TOP + (1 - (p - lo) / (hi - lo)) * PRICE_H

    for i in range(5):
        p = lo + (hi - lo) * i / 4
        y = Y(p)
        o.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}"/>'
                 f'<text x="{LEFT - 6}" y="{y + 4:.1f}" fill="{TEXT}" text-anchor="end">{_fmt(p)}</text>')
    if s.prev_close and lo < s.prev_close < hi:
        y = Y(s.prev_close)
        o.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y:.1f}" y2="{y:.1f}" stroke="{TEXT}" '
                 f'stroke-dasharray="2 6" opacity=".45"/><text x="{LEFT + 4}" y="{y - 4:.1f}" fill="{TEXT}" '
                 f'opacity=".6">prev close</text>')
    for i in range(n):
        up = s.c[i] >= s.o[i]
        col = UP if up else DOWN
        x = X(i)
        y1, y2 = Y(max(s.o[i], s.c[i])), Y(min(s.o[i], s.c[i]))
        o.append(f'<line x1="{x:.1f}" x2="{x:.1f}" y1="{Y(s.h[i]):.1f}" y2="{Y(s.l[i]):.1f}" stroke="{col}" '
                 f'opacity=".8"/><rect x="{x - bw / 2:.1f}" y="{y1:.1f}" width="{bw:.1f}" '
                 f'height="{max(1.0, y2 - y1):.1f}" fill="{col}" opacity="{.95 if up else .85}"/>')
    c = np.asarray(s.c, float)
    lines = [("VWAP", vwap(s.h, s.l, s.c, s.v), PALETTE[4], "6 4"),
             ("EMA 9", ema(c, 9), PALETTE[0], ""), ("EMA 21", ema(c, 21), PALETTE[1], "")]
    for name, vals, col, dash in lines:
        d = "M" + " L".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(vals))
        dash_attr = f' stroke-dasharray="{dash}"' if dash else ""
        o.append(f'<path d="{d}" fill="none" stroke="{col}" stroke-width="1.6"{dash_attr} opacity=".9"/>')
    marks = []
    if position and position.get("avg"):
        marks.append(("ENTRY", position["avg"], TEXT))
    for name, val in (levels or {}).items():
        if isinstance(val, (int, float)):
            marks.append((name.upper(), float(val), DOWN if "stop" in name.lower() else UP))
    for name, val, col in marks:
        y = Y(val)
        o.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y:.1f}" y2="{y:.1f}" stroke="{col}" '
                 f'stroke-width="1.2" stroke-dasharray="8 4"/><text x="{W - RIGHT + 4}" y="{y + 4:.1f}" '
                 f'fill="{col}">{name}</text>')
    py = Y(s.price)
    pc = UP if a["change"] >= 0 else DOWN
    o.append(f'<rect x="{W - RIGHT + 2}" y="{py - 9:.1f}" width="{RIGHT - 4}" height="18" fill="{pc}"/>'
             f'<text x="{W - RIGHT / 2:.1f}" y="{py + 4:.1f}" fill="#03121a" text-anchor="middle" '
             f'font-weight="700">{_fmt(s.price)}</text>')
    vt = TOP + PRICE_H + GAP
    vmax = max(s.v) or 1.0
    for i in range(n):
        hgt = VOL_H * s.v[i] / vmax
        col = UP if s.c[i] >= s.o[i] else DOWN
        o.append(f'<rect x="{X(i) - bw / 2:.1f}" y="{vt + VOL_H - hgt:.1f}" width="{bw:.1f}" '
                 f'height="{hgt:.1f}" fill="{col}" opacity=".45"/>')
    o.append(f'<text x="{LEFT - 6}" y="{vt + 10}" fill="{TEXT}" text-anchor="end" opacity=".7">VOL</text>')
    rt = vt + VOL_H + GAP
    for lvl in (30, 70):
        y = rt + (1 - lvl / 100) * RSI_H
        o.append(f'<line x1="{LEFT}" x2="{W - RIGHT}" y1="{y:.1f}" y2="{y:.1f}" stroke="{GRID}" '
                 f'stroke-dasharray="3 4"/><text x="{LEFT - 6}" y="{y + 4:.1f}" fill="{TEXT}" '
                 f'text-anchor="end" opacity=".7">{lvl}</text>')
    r = rsi(c)
    pts = [(X(i), rt + (1 - v / 100) * RSI_H) for i, v in enumerate(r) if not np.isnan(v)]
    if len(pts) > 1:
        o.append(f'<path d="M{" L".join(f"{x:.1f},{y:.1f}" for x, y in pts)}" fill="none" '
                 f'stroke="{WARN}" stroke-width="1.4"/>')
    o.append(f'<text x="{W - RIGHT + 4}" y="{rt + RSI_H / 2 + 4:.1f}" fill="{WARN}">RSI</text>')
    for i in range(0, n, max(1, n // 6)):
        o.append(f'<text x="{X(i):.1f}" y="{H - 2}" fill="{TEXT}" text-anchor="middle" opacity=".7">'
                 f'{_clock(s.t[i])}</text>')
    o.append("</svg>")
    return "".join(o)


def card(s: Series, a: dict, color: str) -> str:
    col = UP if a["change"] >= 0 else DOWN
    tail = "" if s.open_now else " · closed"
    return (f'<div style="flex:1;min-width:150px;border-left:3px solid {color};padding:2px 10px">'
            f'<div style="opacity:.75;font-size:12px">{html.escape(s.symbol)} '
            f'<span style="opacity:.7">{html.escape(s.name[:22])}</span></div>'
            f'<div style="font-size:24px;color:{col}">{_fmt(s.price)}</div>'
            f'<div style="font-size:11px;color:{col}">{a["change"]:+.2f} ({a["change_pct"]:+.2f}%){tail}</div>'
            f'<div style="font-size:11px;opacity:.75">{html.escape(", ".join(a["signals"][:3]))}</div></div>')


def board(main: Series, stats: dict, others: list[tuple[Series, dict]], interval: float,
          position: dict | None, levels: dict | None, note: str = "") -> str:
    a = stats
    dot = UP if main.open_now else WARN
    state = "LIVE" if main.open_now else "MARKET CLOSED"
    head = (f'<div style="display:flex;align-items:center;gap:10px;margin:0 0 6px;color:{TEXT}">'
            f'<span style="width:9px;height:9px;border-radius:50%;background:{dot}"></span>'
            f'<b style="letter-spacing:.08em">{html.escape(main.symbol)}</b>'
            f'<span style="opacity:.7">{html.escape(main.name)}</span>'
            f'<span style="margin-left:auto;opacity:.6">{state} · {main.source} · every {interval:g} s · '
            f'{time.strftime("%H:%M:%S")}</span></div>')
    legend = (f'<div style="display:flex;gap:14px;font-size:11px;opacity:.8;margin:4px 0">'
              f'<span style="color:{PALETTE[0]}">EMA 9</span><span style="color:{PALETTE[1]}">EMA 21</span>'
              f'<span style="color:{PALETTE[4]}">VWAP</span><span style="color:{WARN}">RSI 14</span></div>')
    metrics = [("Change", f'{a["change"]:+.2f} ({a["change_pct"]:+.2f}%)'),
               ("Day range", f"{_fmt(main.day_low)} - {_fmt(main.day_high)}"),
               ("VWAP", _fmt(a["vwap"]) if a["vwap"] else "-"),
               ("RSI 14", f'{a["rsi"]:.0f}' if a["rsi"] is not None else "-"),
               ("Volume", f'x{a["vol_ratio"]:.1f} avg' if a["vol_ratio"] else "-")]
    if position:
        pl = float(position.get("pl") or 0.0)
        metrics.append(("Paper position", f'{position.get("qty")} @ {_fmt(float(position.get("avg") or 0))} '
                                          f'({pl:+.2f} USD)'))
    tiles = "".join(f'<div style="min-width:110px"><div style="opacity:.6;font-size:11px">{k}</div>'
                    f'<div style="font-size:15px">{html.escape(v)}</div></div>' for k, v in metrics)
    cards = "".join(card(s, st, PALETTE[(i + 1) % len(PALETTE)]) for i, (s, st) in enumerate(others))
    foot = ('<div style="margin-top:8px;font-size:12px;line-height:1.5;opacity:.85">'
            + html.escape(sentence(main, a)) + "." + (f"<br>{html.escape(note)}" if note else "")
            + '<br><span style="opacity:.6">Descriptive analysis, not a trade signal. Orders go only through '
              'the paper account and your confirmation.</span></div>')
    return (f'<div style="color:{TEXT}">{head}{svg(main, a, position, levels)}{legend}'
            f'<div style="display:flex;flex-wrap:wrap;gap:16px;margin-top:6px">{tiles}</div>'
            + (f'<div style="display:flex;flex-wrap:wrap;gap:10px;margin-top:10px">{cards}</div>' if cards else "")
            + f"{foot}</div>")


def _keys_or_none():
    try:
        from core.market import broker

        return broker.keys()
    except Exception:
        return None


class Watch:
    def __init__(self, symbols: list[str], interval: float = 5.0, minutes: float = 60.0,
                 publish: Callable[[str, str], None] | None = None, visible: Callable[[], bool] | None = None,
                 source: Source | None = None, levels: dict | None = None, alert: Callable[[str], None] | None = None):
        clean = []
        for x in symbols:
            sym = str(x or "").strip().upper().lstrip("$")
            if sym and sym.replace(".", "").replace("-", "").isalnum() and len(sym) <= 10 and sym not in clean:
                clean.append(sym)
        if not clean:
            raise MarketError("no valid ticker")
        self.symbols = clean[:MAX_TICKERS]
        self.interval = max(2.0, min(120.0, float(interval or 5.0)))
        self.duration = max(60.0, min(8 * 3600.0, float(minutes or 60.0) * 60.0))
        self.publish = publish
        self.visible = visible or (lambda: True)
        self.source = source or Source(alpaca_keys=_keys_or_none())
        self.levels: dict = dict(levels or {})
        self.alert = alert
        self.data: dict[str, Series] = {}
        self.stats: dict[str, dict] = {}
        self.positions: dict[str, dict] = {}
        self.errors: dict[str, str] = {}
        self.fired: set[tuple[str, str]] = set()
        self.stop_flag = threading.Event()
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()
        self.last_pos = 0.0

    @property
    def title(self) -> str:
        return "MARKET · " + " · ".join(self.symbols)

    @property
    def running(self) -> bool:
        return bool(self.thread and self.thread.is_alive() and not self.stop_flag.is_set())

    def start(self) -> None:
        self.thread = threading.Thread(target=self._loop, daemon=True, name="stock-watch")
        self.thread.start()

    def stop(self) -> None:
        self.stop_flag.set()

    def add(self, symbol: str) -> str:
        sym = symbol.strip().upper()
        with self.lock:
            if sym in self.symbols:
                return f"{sym} is already on the board."
            if len(self.symbols) >= MAX_TICKERS:
                return f"The board holds {MAX_TICKERS} tickers; remove one first."
            self.symbols.append(sym)
        return f"Added {sym}."

    def remove(self, symbol: str) -> str:
        sym = symbol.strip().upper()
        with self.lock:
            if sym not in self.symbols:
                return f"{sym} is not on the board."
            if len(self.symbols) == 1:
                return "That is the only ticker; stop the watch instead."
            self._bind_levels()
            self.symbols.remove(sym)
            self.data.pop(sym, None)
        return f"Removed {sym}."

    def focus(self, symbol: str) -> str:
        sym = symbol.strip().upper()
        with self.lock:
            if sym not in self.symbols:
                return f"{sym} is not on the board."
            self._bind_levels()
            self.symbols.remove(sym)
            self.symbols.insert(0, sym)
        return f"{sym} is the main chart now."

    def set_level(self, name: str, price: float, symbol: str = "") -> str:
        with self.lock:
            sym = symbol.strip().upper().lstrip("$") or self.symbols[0]
            if sym not in self.symbols:
                return f"{sym} is not on the board."
            self.levels[(sym, name)] = price
            self.fired.discard((sym, name))
        return f"The {name} line for {sym} is at {price:g}; I will say when the price reaches it."

    def _bind_levels(self) -> None:
        for name in [k for k in self.levels if isinstance(k, str)]:
            self.levels.setdefault((self.symbols[0], name), self.levels.pop(name))

    def _positions(self) -> None:
        if time.monotonic() - self.last_pos < 30.0 or not self.source.alpaca:
            return
        self.last_pos = time.monotonic()
        try:
            from core.market import broker

            rows = broker.Paper().positions()
        except Exception:
            return
        self.positions = {str(p.get("symbol")).upper(): {"qty": p.get("qty"),
                                                         "avg": float(p.get("avg_entry_price") or 0),
                                                         "pl": float(p.get("unrealized_pl") or 0)}
                          for p in rows or []}

    def tick(self) -> None:
        with self.lock:
            symbols = list(self.symbols)
        for sym in symbols:
            try:
                s = self.source.series(sym)
            except MarketError as e:
                self.errors[sym] = str(e)
                continue
            self.errors.pop(sym, None)
            self.data[sym] = s
            self.stats[sym] = analyze(s)
        self._positions()
        self._check_levels()

    def _check_levels(self) -> None:
        if not self.alert:
            return
        with self.lock:
            self._bind_levels()
            levels = [(key, val) for key, val in self.levels.items() if key[0] in self.symbols]
        for (sym, name), val in levels:
            s = self.data.get(sym)
            if not s or not isinstance(val, (int, float)) or (sym, name) in self.fired:
                continue
            crossed = s.price <= val if "stop" in name.lower() or "below" in name.lower() else s.price >= val
            if crossed:
                self.fired.add((sym, name))
                self.alert(f"{s.symbol} reached the {name} level {val:g}: now {s.price:.2f}.")

    def render(self) -> str:
        with self.lock:
            self._bind_levels()
            symbols = list(self.symbols)
            levels = {name: val for (sym, name), val in self.levels.items() if sym == symbols[0]}
        main = self.data.get(symbols[0])
        if not main:
            err = self.errors.get(symbols[0], "loading")
            return f'<div style="color:{TEXT}">{html.escape(symbols[0])}: {html.escape(err)}</div>'
        others = [(self.data[s], self.stats[s]) for s in symbols[1:] if s in self.data]
        note = "; ".join(f"{k}: {v}" for k, v in self.errors.items())
        return board(main, self.stats[symbols[0]], others, self.interval,
                     self.positions.get(symbols[0]) or self.positions.get(main.symbol), levels, note)

    def report(self) -> str:
        parts = [sentence(self.data[s], self.stats[s]) for s in self.symbols if s in self.data]
        parts += [f"{k}: {v}" for k, v in self.errors.items()]
        return ". ".join(parts) + "." if parts else "No market data yet."

    def _loop(self) -> None:
        began = time.monotonic()
        while not self.stop_flag.is_set() and time.monotonic() - began < self.duration:
            self.tick()
            if self.publish and self.visible():
                try:
                    self.publish(self.title, self.render())
                except Exception as e:
                    print(f"[Watch] publish failed: {e}")
            main = self.data.get(self.symbols[0])
            wait = self.interval if (main is None or main.open_now) else max(60.0, self.interval)
            self.stop_flag.wait(wait)
        self.stop_flag.set()


_current: Watch | None = None


def current() -> Watch | None:
    return _current if _current and _current.running else None


def begin(w: Watch) -> Watch:
    global _current
    if _current:
        _current.stop()
    _current = w
    w.start()
    return w

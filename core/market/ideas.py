from __future__ import annotations

import json
import re
import time

from core.market import kit
from core.market.kit import MarketError
from core.market.watch import Series, Source, rsi

SCAN = "trader/ideas-scan.json"
SCAN_MAX_AGE = 6 * 3600
UNIVERSE_MAX_AGE = 30 * 86400
SCAN_TIMEOUT = 1500.0
CANDIDATES = 15
MIN_DAYS = 200
MIN_DOLLARS = 20_000_000
TICKER = re.compile(r"[A-Z]{1,5}([.-][A-Z])?")
NOTE = "These are rules about past prices, not a forecast and not advice."

RULES = (
    ("above its 50-day average", lambda f: f["price"] > f["ma50"]),
    ("50-day average above the 200-day", lambda f: f["ma50"] > f["ma200"]),
    ("up over three months", lambda f: f["change_3m"] > 0),
    ("RSI between 45 and 70", lambda f: 45 <= f["rsi"] <= 70),
    ("within 15% of its 52-week high", lambda f: f["from_high"] >= -15),
    ("heavily traded", lambda f: f["dollars"] >= MIN_DOLLARS),
    ("daily swings under 4%", lambda f: f["atr"] / f["price"] < 0.04),
)


def tickers(raw) -> list[str]:
    parts = raw if isinstance(raw, (list, tuple)) else re.split(r"[\s,;]+", str(raw or ""))
    out = []
    for p in parts:
        sym = str(p).strip().upper().lstrip("$")
        if TICKER.fullmatch(sym) and sym not in out:
            out.append(sym)
    return out[:CANDIDATES]


def facts(s: Series) -> dict:
    end = len(s.c) - 1 if s.open_now else len(s.c)
    c, h, lo, v = s.c[:end], s.h[:end], s.l[:end], s.v[:end]
    if len(c) < MIN_DAYS or not s.price:
        raise MarketError(f"{s.symbol}: only {len(c)} days of prices, {MIN_DAYS} are needed")
    swings = [max(h[i], c[i - 1]) - min(lo[i], c[i - 1]) for i in range(len(c) - 14, len(c))]
    top = max(max(h[-252:]), s.price)
    f = {
        "symbol": s.symbol, "name": s.name, "price": s.price,
        "ma50": sum(c[-50:]) / 50, "ma200": sum(c[-200:]) / 200,
        "rsi": float(rsi(c)[-1]), "atr": sum(swings) / len(swings),
        "change_3m": (s.price / c[-63] - 1) * 100, "from_high": (s.price / top - 1) * 100,
        "dollars": sum(a * b for a, b in zip(c[-20:], v[-20:])) / 20,
    }
    f["met"] = [name for name, rule in RULES if rule(f)]
    f["missed"] = [name for name, rule in RULES if not rule(f)]
    return f


def rate(symbols, source: Source | None = None) -> tuple[list[dict], dict[str, str]]:
    source = source or Source()
    rows, errors = [], {}
    for sym in symbols:
        try:
            rows.append(facts(source.chart(sym, "1d", "1y")))
        except MarketError as e:
            errors[sym] = str(e)
    rows.sort(key=lambda f: (-len(f["met"]), -f["dollars"]))
    return rows, errors


def _fresh(path, age: float) -> bool:
    return path.exists() and time.time() - path.stat().st_mtime < age


def scan() -> list[str]:
    kit.ensure_config()
    universe, found = kit.TRADER / "universe.txt", kit.HOME / SCAN
    if not _fresh(universe, UNIVERSE_MAX_AGE):
        code, out = kit.run("scanner", ["universe"], timeout=SCAN_TIMEOUT)
        if code and not universe.exists():
            raise MarketError(f"the list of stocks could not be downloaded: {out[-300:]}")
    if not _fresh(found, SCAN_MAX_AGE):
        began = time.time()
        _, out = kit.run("scanner", ["daily", "--out", SCAN, "--show", "5", "--quiet"], timeout=SCAN_TIMEOUT)
        if not found.exists() or found.stat().st_mtime < began - 2:
            raise MarketError(f"the market scan did not finish: {out[-300:]}")
    try:
        doc = json.loads(found.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise MarketError(f"the market scan could not be read: {e}") from e
    rising = {"breakout_20d", "bull_flag", "reclaim_ma20"}
    return [h["symbol"] for h in doc.get("hits") or [] if rising & set(h.get("setups") or [])][:CANDIDATES]


def table(rows: list[dict], errors: dict[str, str]) -> str:
    lines = ["| Stock | Price | Rules met | 3 months | From the high | Misses |", "|---|---|---|---|---|---|"]
    for f in rows:
        name = " ".join(f["name"].replace("|", " ").split())[:32]
        lines.append(f"| {f['symbol']} {name} | {f['price']:.2f} | {len(f['met'])}/{len(RULES)} | "
                     f"{f['change_3m']:+.1f}% | {f['from_high']:.1f}% | {', '.join(f['missed']) or 'none'} |")
    lines += [""] + [f"{e}" for e in errors.values()]
    return "\n".join(lines + ["Rules: " + "; ".join(n for n, _ in RULES) + ".", NOTE])


def spoken(rows: list[dict]) -> str:
    if not rows:
        return "No stock could be checked. " + NOTE
    best = [f for f in rows if not f["missed"]][:3]
    if best:
        head = "All rules are met by " + ", ".join(f"{f['symbol']} at {f['price']:.2f}" for f in best) + "."
    else:
        f = rows[0]
        head = (f"No stock meets every rule. Closest is {f['symbol']} with {len(f['met'])} of {len(RULES)}; "
                f"it misses: {', '.join(f['missed'])}.")
    return f"{head} {len(rows)} stocks are in the table. {NOTE}"

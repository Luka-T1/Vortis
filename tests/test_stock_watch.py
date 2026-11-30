import json

import numpy as np
import pytest

from core.market import watch
from core.market.kit import MarketError
import plugins.stock_watch as stock_watch

CHART = {"chart": {"result": [{"meta": {
    "currency": "USD", "symbol": "AAPL", "regularMarketTime": 1796050386, "regularMarketPrice": 357.225,
    "regularMarketDayHigh": 359.44, "regularMarketDayLow": 357.0, "shortName": "Apple Inc.",
    "chartPreviousClose": 358.54, "previousClose": 358.54,
    "currentTradingPeriod": {"regular": {"start": 1796049000, "end": 1796072400}}},
    "timestamp": [1796049000, 1796049300, 1796049600, 1796049900, 1796050200, 1796050386],
    "indicators": {"quote": [{
        "low": [357.0, 357.33, 357.21, 357.9, 357.11, 357.225],
        "open": [359.05, 358.13, 357.81, 358.45, 358.42, 357.225],
        "close": [358.19, 357.82, 358.44, 358.39, 357.15, None],
        "high": [359.44, 358.28, 358.55, 358.65, 358.45, 357.225],
        "volume": [2065959, 531488, 494938, 497790, 282242, 0]}]}}], "error": None}}


def test_parse_real_yahoo_payload_skips_empty_bar():
    s = watch.parse_chart(CHART, "aapl")
    assert s.symbol == "AAPL" and s.name == "Apple Inc."
    assert len(s.c) == 5 and s.c[-1] == pytest.approx(357.15)
    assert s.price == pytest.approx(357.225) and s.prev_close == pytest.approx(358.54)


def test_yahoo_error_is_reported():
    with pytest.raises(MarketError, match="No data found"):
        watch.parse_chart({"chart": {"result": None, "error": {"code": "Not Found",
                                                               "description": "No data found"}}}, "ZZZZ")


def test_indicators():
    flat = watch.ema([5.0] * 30, 9)
    assert flat[-1] == pytest.approx(5.0)
    up = watch.rsi(list(range(1, 40)))
    assert up[-1] == pytest.approx(100.0)
    zig = watch.rsi([10, 11] * 20)
    assert 40 < zig[-1] < 60
    vw = watch.vwap([2, 4], [0, 2], [1, 3], [1, 3])
    assert vw[-1] == pytest.approx((1 * 1 + 3 * 3) / 4)


def _series(prices, prev=100.0, vols=None):
    s = watch.Series("TEST", "Test Co")
    for i, p in enumerate(prices):
        s.t.append(1796049000 + 60 * i)
        s.o.append(p)
        s.h.append(p + 0.2)
        s.l.append(p - 0.2)
        s.c.append(p)
        s.v.append((vols or [1000] * len(prices))[i])
    s.price, s.prev_close = prices[-1], prev
    s.day_high, s.day_low = max(s.h), min(s.l)
    s.open_now = True
    return s


def test_analysis_signals():
    vols = [1000] * 39 + [9000]
    s = _series([100 + 0.5 * i for i in range(40)], vols=vols)
    a = watch.analyze(s)
    assert a["change_pct"] == pytest.approx(19.5)
    assert "above VWAP" in a["signals"]
    assert any("overbought" in x for x in a["signals"])
    assert any("volume spike" in x for x in a["signals"])
    assert a["slope"] == pytest.approx(0.5)
    assert "TEST" in watch.sentence(s, a)


def test_board_renders_position_and_levels():
    s = _series([100 + np.sin(i / 3) for i in range(60)])
    a = watch.analyze(s)
    html = watch.board(s, a, [], 5, {"qty": "3", "avg": 100.2, "pl": 1.5}, {"stop": 98.0, "target": 103.0})
    assert html.count("<svg") == 1 and "ENTRY" in html and "STOP" in html and "TARGET" in html
    assert "Paper position" in html and "not a trade signal" in html


class FakeSource:
    alpaca = None

    def __init__(self):
        self.prices = {"TSLA": [100.0], "NVDA": [50.0]}
        self.n = 0

    def series(self, sym):
        if sym == "BAD":
            raise MarketError("BAD: Yahoo did not answer")
        self.n += 1
        base = self.prices.get(sym, [10.0])[0]
        s = _series([base + 0.1 * i for i in range(30)] + [base + self.n], prev=base)
        s.symbol = sym
        return s


def test_watch_tick_report_levels_and_tickers():
    said = []
    w = watch.Watch(["tsla", "nvda", "bad", "$tsla"], 5, 10, source=FakeSource(), alert=said.append)
    assert w.symbols == ["TSLA", "NVDA", "BAD"]
    w.levels["target"] = 101.0
    w.tick()
    assert "TSLA" in w.report() and "BAD" in w.report()
    assert said and "target" in said[0]
    w.tick()
    assert len(said) == 1
    assert "MARKET" in w.title and "<svg" in w.render()
    assert w.focus("NVDA") == "NVDA is the main chart now." and w.symbols[0] == "NVDA"
    assert "Removed" in w.remove("BAD") and "Added" in w.add("AMD")
    assert "remove one first" in w.add("META") or len(w.symbols) <= watch.MAX_TICKERS


def test_watch_rejects_garbage():
    with pytest.raises(MarketError):
        watch.Watch(["", "!!!"], source=FakeSource())


def test_plugin_flow(monkeypatch):
    shown = []
    monkeypatch.setattr(stock_watch, "_publisher", lambda: (lambda t, m: shown.append(t), lambda: True))
    monkeypatch.setattr(watch, "Source", lambda **kw: FakeSource())
    monkeypatch.setattr(watch, "_keys_or_none", lambda: None)
    out = stock_watch.run({"action": "start", "tickers": "TSLA, NVDA", "interval": 2})
    try:
        assert "TSLA, NVDA" in out
        w = watch.current()
        assert w is not None
        for _ in range(50):
            if shown:
                break
            w.stop_flag.wait(0.05)
        assert shown and shown[0].startswith("MARKET")
        assert "TSLA" in stock_watch.run({"action": "status"})
        assert "target line" in stock_watch.run({"action": "level", "name": "target", "price": 200})
        assert "price" in stock_watch.run({"action": "level", "name": "stop"})
    finally:
        assert "Stopped" in stock_watch.run({"action": "stop"})
    assert "No market board" in stock_watch.run({"action": "status"})

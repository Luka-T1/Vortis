import json

import pytest

import plugins.market as market
from core import confirm
from core.market import auto, broker, ideas, kit
from core.market.kit import MarketError
from core.market.watch import Series

OPEN = "2026-10-19T10:15:00.123456789-04:00"


@pytest.fixture
def trader(tmp_path, monkeypatch):
    monkeypatch.setattr(kit, "HOME", tmp_path)
    monkeypatch.setattr(kit, "TRADER", tmp_path / "trader")
    monkeypatch.setattr(kit, "CONFIG", tmp_path / "trader" / "config.json")
    monkeypatch.setattr(kit, "HALT", tmp_path / "trader" / "state" / "halt")
    monkeypatch.setattr(broker, "keys", lambda *a: ("k", "s"))
    monkeypatch.setattr(auto, "ensure", lambda say: True)
    real = kit.run

    def pinned(tool, args=(), timeout=0):
        return real(tool, [*args, "--now", "2026-10-19 10:15"])

    monkeypatch.setattr(kit, "run", pinned)
    return tmp_path


class Paper:
    def __init__(self, **kw):
        self.sent, self.held, self.orders = [], [], []
        self.stamp, self.open, self.equity, self.error = OPEN, True, 100000, None
        self.__dict__.update(kw)

    def clock(self):
        return {"timestamp": self.stamp, "is_open": self.open}

    def account(self):
        return {"cash": "100000", "equity": str(self.equity), "last_equity": "100000"}

    def positions(self):
        return self.held

    def open_orders(self):
        return self.orders

    def submit(self, order):
        if self.error:
            raise MarketError(self.error)
        self.sent.append(order)
        return {"id": f"o{len(self.sent)}"}


def history(symbol="AAA", price=50.0, rising=True):
    closes = [price * (1 - 0.0008 * (259 - i)) + (0.3 if i % 2 else -0.3) for i in range(260)]
    if not rising:
        closes.reverse()
    return Series(symbol=symbol, name=symbol, t=list(range(260)), o=closes, h=[c + 0.5 for c in closes],
                  l=[c - 0.5 for c in closes], c=closes, v=[2_000_000.0] * 260, price=closes[-1])


class Source:
    def __init__(self, **known):
        self.known = known

    def chart(self, symbol, interval, span):
        assert (interval, span) == ("1d", "1y")
        if symbol not in self.known:
            raise MarketError(f"{symbol}: no data")
        return self.known[symbol]


GOOD = Source(AAA=history("AAA"), BBB=history("BBB"), CCC=history("CCC"), DOWN=history("DOWN", rising=False))


def on(symbols=("AAA",)):
    auto.turn_on(list(symbols), auto.limits(kit.ensure_config()), auto.dt.date(2026, 10, 19))


def test_rules_tell_a_rising_stock_from_a_falling_one():
    rows, errors = ideas.rate(["DOWN", "AAA", "NOPE"], GOOD)
    assert [f["symbol"] for f in rows] == ["AAA", "DOWN"] and "NOPE" in errors
    assert not rows[0]["missed"] and "up over three months" in rows[1]["missed"]
    assert "AAA" in ideas.spoken(rows) and "not advice" in ideas.table(rows, errors)


def test_short_history_is_refused_and_todays_bar_is_left_out():
    s = history()
    whole = ideas.facts(s)
    s.open_now = True
    s.v[-1] = 9e12
    assert ideas.facts(s)["dollars"] < whole["dollars"] * 1.1
    s.c = s.c[:100]
    with pytest.raises(MarketError, match="days of prices"):
        ideas.facts(s)


@pytest.mark.parametrize("raw, want", [("nvda, $MU brk.b", ["NVDA", "MU", "BRK.B"]), ("", []),
                                       ("../x, 123, TOOLONGNAME", []), ("KO KO", ["KO"])])
def test_tickers(raw, want):
    assert ideas.tickers(raw) == want


def test_buys_once_a_day_with_a_stop_and_within_the_limits(trader):
    on()
    paper = Paper()
    text = auto.step(paper, GOOD)
    assert "ordered" in text and len(paper.sent) == 1
    order = paper.sent[0]
    price, stop = GOOD.known["AAA"].price, float(order["stop_loss_stop_price"])
    qty = int(order["qty"])
    assert order["order_class"] == "bracket" and stop < price < float(order["take_profit_limit_price"])
    assert qty * (price - stop) <= 10.01 and qty * price <= 400
    assert "why" not in order and "plan" not in order
    assert auto.step(paper, GOOD) == "" and len(paper.sent) == 1
    log = json.loads((trader / "trader/state/broker.json").read_text())["orders"]
    assert log[0]["reply"] == "standing permission given on screen" and log[-1]["status"] == "placed"


def test_two_trades_a_day_at_most_and_held_stocks_are_skipped(trader):
    on(["AAA", "BBB", "CCC", "DOWN"])
    paper = Paper(held=[{"symbol": "AAA", "qty": "1", "market_value": "50", "current_price": "50"}])
    auto.step(paper, GOOD)
    assert sorted(o["symbol"] for o in paper.sent) == ["BBB", "CCC"]


def test_the_budget_counts_what_is_already_invested(trader):
    on()
    paper = Paper(held=[{"symbol": "ZZZ", "qty": "9", "market_value": "450", "current_price": "50"}])
    auto.step(paper, GOOD)
    assert not paper.sent


@pytest.mark.parametrize("change", [{"open": False}, {"stamp": "2026-10-19T09:40:00-04:00"},
                                    {"stamp": "2026-10-19T15:45:00-04:00"}, {"equity": 99970}])
def test_nothing_is_bought_outside_the_window_or_after_a_loss(trader, change):
    on()
    paper = Paper(**change)
    auto.step(paper, GOOD)
    assert not paper.sent


def test_falling_stock_is_not_bought(trader):
    on(["DOWN"])
    paper = Paper()
    assert auto.step(paper, GOOD) == "" and not paper.sent


def test_stop_expiry_and_changed_limits_end_the_buying(trader):
    on()
    kit.halt(True)
    paper = Paper()
    assert auto.step(paper, GOOD) == "" and not paper.sent
    kit.halt(False)
    assert "expired" in auto.step(Paper(stamp="2026-12-01T10:15:00-05:00"), GOOD) and not auto.is_on()
    on()
    cfg = json.loads(kit.CONFIG.read_text())
    kit.CONFIG.write_text(json.dumps({**cfg, "max_loss_per_trade_usd": 500}))
    assert "limits changed" in auto.step(paper, GOOD) and not paper.sent and not auto.is_on()
    kit.CONFIG.write_text(json.dumps({**cfg, "paper": False}))
    on()
    assert "paper account" in auto.step(paper, GOOD) and not paper.sent


def test_stop_between_planning_and_sending(trader, monkeypatch):
    on()
    paper, real = Paper(), kit.run

    def run(tool, args=(), timeout=0):
        if "approve" in args:
            kit.halt(True)
        return real(tool, args)

    monkeypatch.setattr(kit, "run", run)
    assert "stopped" in auto.step(paper, GOOD) and not paper.sent


def test_a_refused_order_is_reported_and_not_repeated(trader):
    on()
    paper = Paper(error="Alpaca refused (403)")
    assert "failed: Alpaca refused" in auto.step(paper, GOOD)
    paper.error = None
    assert auto.step(paper, GOOD) == "" and not paper.sent


def test_a_failed_check_is_retried_then_reported(trader):
    on([])
    paper = Paper()
    ideas_scan = ideas.scan
    try:
        ideas.scan = lambda: (_ for _ in ()).throw(MarketError("no network"))
        assert [bool(auto.step(paper, GOOD)) for _ in range(4)] == [False, False, True, False]
    finally:
        ideas.scan = ideas_scan


def test_switching_it_on_needs_the_screen(trader, monkeypatch):
    asked = []
    monkeypatch.setattr(confirm, "pending_title", lambda: "")
    monkeypatch.setattr(confirm, "request", lambda key, title, detail, run: asked.append((detail, run)) or "pending")
    assert market.run({"mode": "auto_on", "tickers": "NVDA, KO"}) == "pending" and not auto.is_on()
    assert "500 USD" in asked[0][0] and "NVDA, KO" in asked[0][0]
    assert "on until" in asked[0][1]() and auto.load()["symbols"] == ["NVDA", "KO"]
    market.run({"mode": "auto_off"})
    assert not auto.is_on()
    market.run({"mode": "auto_on"})
    cfg = json.loads(kit.CONFIG.read_text())
    kit.CONFIG.write_text(json.dumps({**cfg, "budget": 90000}))
    assert "stays off" in asked[1][1]() and not auto.is_on()
    assert "recognise" in market.run({"mode": "auto_on", "tickers": "!!"})


def test_standing_permission_is_closed_to_the_model(trader):
    with pytest.raises(MarketError):
        kit.check_model_args("ticket", ["approve", "--index", "1", "--standing", "--reply", "x"])


def test_stop_keeps_the_orders_that_protect_positions(monkeypatch):
    gone = []
    paper = broker.Paper.__new__(broker.Paper)
    monkeypatch.setattr(paper, "open_orders", lambda: [{"id": "b", "side": "buy"}, {"id": "s", "side": "sell"}])
    monkeypatch.setattr(paper, "_call", lambda method, path, **kw: gone.append((method, path)))
    assert len(paper.cancel_entries()) == 1 and gone == [("DELETE", "/v2/orders/b")]

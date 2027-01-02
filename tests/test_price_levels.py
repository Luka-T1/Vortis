from types import SimpleNamespace as NS

import pytest

import plugins.stock_watch as stock_watch
from core.market import watch


@pytest.fixture
def board(monkeypatch):
    prices, said = {"TSLA": 250.0, "NVDA": 130.0}, []
    w = watch.Watch(["TSLA", "NVDA"], source=NS(alpaca=None), alert=said.append)

    def tick():
        w.data = {s: NS(symbol=s, price=p) for s, p in prices.items() if s in w.symbols}
        w._check_levels()

    monkeypatch.setattr(watch, "current", lambda: w)
    return NS(w=w, prices=prices, said=said, tick=tick)


def _level(**p):
    return stock_watch.run({"action": "level", **p})


def test_a_level_stays_with_its_ticker_after_focus(board):
    assert "stop line for TSLA" in _level(name="stop", price=200)
    board.w.focus("NVDA")
    board.tick()
    assert board.said == []
    board.prices["TSLA"] = 190.0
    board.tick()
    board.tick()
    assert board.said == ["TSLA reached the stop level 200: now 190.00."]


def test_two_tickers_can_have_the_same_level_name(board):
    _level(name="stop", price=200)
    assert "NVDA" in _level(name="stop", price=120, tickers="nvda")
    board.prices.update(TSLA=190.0, NVDA=119.0)
    board.tick()
    assert len(board.said) == 2
    _level(name="stop", price=180)
    board.prices["TSLA"] = 179.0
    board.tick()
    assert len(board.said) == 3 and "180" in board.said[-1]


def test_a_level_for_a_ticker_off_the_board_is_refused(board):
    assert _level(name="stop", price=10, tickers="AMD") == "AMD is not on the board."
    assert board.w.levels == {}


def test_an_old_level_without_a_ticker_belongs_to_the_chart_it_was_drawn_on(board):
    board.w.levels["stop"] = 200.0
    board.w.focus("NVDA")
    board.tick()
    assert board.said == []
    board.w.focus("TSLA")
    board.prices["TSLA"] = 199.0
    board.tick()
    assert board.said == ["TSLA reached the stop level 200: now 199.00."]


def test_a_level_of_a_removed_ticker_is_silent(board):
    _level(name="stop", price=200)
    board.w.remove("TSLA")
    board.tick()
    assert board.said == []


def test_only_the_levels_of_the_main_chart_are_drawn(board, monkeypatch):
    drawn = []
    monkeypatch.setattr(watch, "board", lambda main, a, others, interval, position, levels, note: drawn.append(levels) or "")
    _level(name="stop", price=200)
    board.tick()
    board.w.stats = {"TSLA": {}, "NVDA": {}}
    board.w.render()
    board.w.focus("NVDA")
    board.w.render()
    assert drawn == [{"stop": 200.0}, {}]

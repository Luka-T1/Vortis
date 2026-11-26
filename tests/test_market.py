import json

import pytest

from core import confirm
from core.market import broker, kit
from core.market.kit import MarketError
import plugins.market as market


@pytest.fixture
def trader(tmp_path, monkeypatch):
    monkeypatch.setattr(kit, "HOME", tmp_path)
    monkeypatch.setattr(kit, "TRADER", tmp_path / "trader")
    monkeypatch.setattr(kit, "CONFIG", tmp_path / "trader" / "config.json")
    monkeypatch.setattr(kit, "HALT", tmp_path / "trader" / "state" / "halt")
    keys = tmp_path / "trader.env"
    keys.write_text("APCA_API_KEY_ID=k\nAPCA_API_SECRET_KEY='s'\n", encoding="utf-8")
    monkeypatch.setattr(broker, "KEYS", keys)
    monkeypatch.setattr(broker.keys, "__defaults__", (keys,))
    return tmp_path


def test_defaults_are_small_and_paper(trader):
    cfg = kit.ensure_config()
    assert cfg["paper"] is True and cfg["budget"] <= 500 and cfg["max_loss_per_trade_usd"] <= 10
    assert json.loads(kit.CONFIG.read_text())["allow_margin"] is False


@pytest.mark.parametrize("tool, argv", [
    ("ticket", ["approve", "--index", "1", "--reply", "yes"]),
    ("ticket", ["fill", "--symbol", "TSLA"]),
    ("exit", ["plan", "--write", "../../x.json"]),
    ("budget", ["--write=/etc/passwd"]),
    ("budget", ["--write", "C:\\Users\\x"]),
])
def test_model_cannot_approve_or_escape(tool, argv):
    with pytest.raises(MarketError):
        kit.check_model_args(tool, argv)


def test_model_tool_reports_errors(trader):
    assert kit.model_tool({"tool": "ticket", "args": "approve --index 1 --reply yes"}).startswith("error")
    assert kit.model_tool({"tool": "nope"}).startswith("error")


def test_bracket_maps_to_rest():
    body = broker.to_rest({"symbol": "TSLA", "side": "buy", "qty": "8", "type": "market",
                           "time_in_force": "day", "order_class": "bracket",
                           "take_profit_limit_price": "370.04", "stop_loss_stop_price": "358.32"})
    assert body == {"symbol": "TSLA", "side": "buy", "type": "market", "time_in_force": "day",
                    "order_class": "bracket", "qty": "8", "take_profit": {"limit_price": "370.04"},
                    "stop_loss": {"stop_price": "358.32"}}


def test_keys_missing(tmp_path):
    with pytest.raises(MarketError, match="missing"):
        broker.keys(tmp_path / "none.env")


class Gate:
    def __init__(self):
        self.run = None

    def request(self, key, title, detail, run):
        self.run = run
        return f"pending {title}"


TICKET = {"index": 1, "ready": True, "status": "READY", "plain": "buy 2 AAPL", "fingerprint": "abc",
          "paper": True, "tool_input": {"symbol": "AAPL", "side": "buy", "qty": "2", "type": "market",
                                        "time_in_force": "day"}, "max_loss": 6.0, "stop": 230.0}


def _wire(monkeypatch, ticket, sent, calls):
    gate = Gate()
    monkeypatch.setattr(confirm, "request", gate.request)
    monkeypatch.setattr(confirm, "pending_title", lambda: "")
    monkeypatch.setattr(kit, "ticket", lambda i: dict(ticket))
    monkeypatch.setattr(kit, "run", lambda tool, args=(), timeout=0: calls.append((tool, list(args))) or (0, "ok"))

    class FakePaper:
        def submit(self, tool_input):
            sent.append(tool_input)
            return {"id": "ord-1", "status": "accepted"}

    monkeypatch.setattr(broker, "Paper", FakePaper)
    return gate


def test_place_waits_for_confirm_then_sends(trader, monkeypatch):
    sent, calls = [], []
    gate = _wire(monkeypatch, TICKET, sent, calls)
    out = market.run({"mode": "place", "order": 1})
    assert out.startswith("pending PAPER ORDER") and not sent
    assert gate.run() == "placed ord-1"
    assert sent == [TICKET["tool_input"]]
    assert ("ticket", ["approve", "--index", "1", "--reply", "yes"]) in calls
    assert calls[-1][1][:4] == ["result", "--index", "1", "--status"]


def test_place_refuses_blocked_halted_and_live(trader, monkeypatch):
    sent, calls = [], []
    _wire(monkeypatch, {**TICKET, "ready": False, "status": "BLOCKED by trader-risk: loss"}, sent, calls)
    assert "not ready" in market.run({"mode": "place"})
    kit.halt(True)
    assert "stopped" in market.run({"mode": "place"})
    kit.halt(False)
    cfg = kit.ensure_config()
    kit.CONFIG.write_text(json.dumps({**cfg, "paper": False}))
    assert "Real-money" in market.run({"mode": "place"})
    assert not sent


def test_confirm_after_stop_sends_nothing(trader, monkeypatch):
    sent, calls = [], []
    gate = _wire(monkeypatch, TICKET, sent, calls)
    market.run({"mode": "place"})
    kit.halt(True)
    assert "nothing was sent" in gate.run() and not sent

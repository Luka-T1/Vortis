from __future__ import annotations

import datetime as dt
import json
import math
import os
import threading

from core.market import broker, ideas, kit
from core.market.kit import MarketError

DAYS = 30
EVERY = 300.0
ATTEMPTS = 3
STOP_SWINGS = 2.0
REWARD = 2.0
ORDERS = "trader/auto-orders.json"
RISK = "trader/state/auto-risk.json"
PORTFOLIO = "trader/auto-portfolio.json"
PRICES = "trader/auto-prices.json"
LIMITS = ("budget", "cash_buffer_pct", "max_position_pct", "max_order_usd", "min_order_usd",
          "max_loss_per_trade_usd", "max_daily_loss_usd", "max_trades_per_day", "max_orders_per_day",
          "min_reward_risk", "require_stop", "allow_margin", "allow_short", "paper", "broker")

_lock = threading.RLock()
_wake = threading.Event()
_thread: threading.Thread | None = None


def _path():
    return kit.TRADER / "auto.json"


def _write(path, doc: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(doc, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def load() -> dict:
    try:
        doc = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def _update(**changes) -> dict:
    with _lock:
        doc = {**load(), **changes}
        _write(_path(), doc)
        return doc


def limits(cfg: dict) -> dict:
    return {k: cfg.get(k) for k in LIMITS}


def is_on() -> bool:
    return load().get("on") is True


def turn_on(symbols: list[str], agreed: dict, today: dt.date | None = None) -> dict:
    until = (today or dt.date.today()) + dt.timedelta(days=DAYS)
    return _update(on=True, symbols=list(symbols), limits=agreed, until=until.isoformat(), day="", tries=0, last="")


def turn_off(why: str) -> None:
    _update(on=False, last=why)
    _wake.set()


def _off(why: str) -> str:
    turn_off(why)
    return f"Automatic paper investing is off: {why}."


def order_for(f: dict, cfg: dict, cash: float, day: str) -> dict | None:
    price = f["price"]
    stop = round(price - STOP_SWINGS * f["atr"], 2)
    risk = round(price - stop, 2)
    if stop <= 0 or risk <= 0:
        return None
    room = min(float(cfg["max_order_usd"]), cash,
               float(cfg["budget"]) * float(cfg["max_position_pct"]) / 100)
    qty = math.floor(min(float(cfg["max_loss_per_trade_usd"]) / risk, room / price) + 1e-9)
    if qty < 1:
        return None
    target = round(price + REWARD * risk, 2)
    return {"symbol": f["symbol"], "side": "buy", "qty": str(qty), "type": "market", "time_in_force": "gtc",
            "order_class": "bracket", "take_profit_limit_price": f"{target:.2f}",
            "stop_loss_stop_price": f"{stop:.2f}", "client_order_id": f"vortis-auto-{day}-{f['symbol']}",
            "why": "; ".join(f["met"]), "plan": {"entry": round(price, 2), "stop": stop, "target": target}}


def _plan(state: dict, cfg: dict, paper, day: str, stamp: str, source) -> list[dict]:
    positions, pending = paper.positions(), paper.open_orders()
    busy = {str(x.get("symbol")).upper() for x in [*positions, *pending]}
    invested = sum(abs(float(p.get("market_value") or 0)) for p in positions)
    cash = min(float(paper.account().get("cash") or 0), float(cfg["budget"]) - invested)
    spend = cash - float(cfg["budget"]) * float(cfg["cash_buffer_pct"]) / 100
    if spend < float(cfg["min_order_usd"]):
        return []
    wanted = [s for s in (state.get("symbols") or ideas.scan()) if s not in busy]
    rows, _ = ideas.rate(wanted, source)
    orders, prices = [], {str(p["symbol"]).upper(): float(p.get("current_price") or 0) for p in positions}
    for f in rows:
        if f["missed"] or len(orders) >= int(cfg["max_trades_per_day"]):
            continue
        order = order_for(f, cfg, spend, day)
        if order:
            orders.append(order)
            prices[f["symbol"]] = f["price"]
            spend -= int(order["qty"]) * f["price"]
    if orders:
        _write(kit.HOME / ORDERS, {"orders": orders})
        _write(kit.HOME / PRICES, {"as_of": stamp, "prices": prices})
        _write(kit.HOME / PORTFOLIO, {"cash": round(cash, 2), "positions": [
            {"ticker": p["symbol"], "shares": p.get("qty")} for p in positions]})
    return orders


def _send(index: int, order: dict, paper) -> str:
    files = ["--orders", ORDERS, "--risk", RISK]
    ticket = kit.ticket(index, *files)
    sym = order["symbol"]
    if not ticket.get("ready") or not ticket.get("paper"):
        return f"{sym} was not bought: {ticket.get('status')}"
    exact = {k: v for k, v in order.items() if k not in ("why", "plan")}
    if ticket.get("tool_input") != exact:
        return f"{sym} was not bought: the order changed after it was planned"
    code, out = kit.run("ticket", ["approve", "--index", str(index), "--standing",
                                   "--reply", "standing permission given on screen", *files])
    if code:
        return f"{sym} was not bought: {out[-200:]}"
    result = ["result", "--index", str(index), *files]
    if kit.halted() or not is_on():
        kit.run("ticket", [*result, "--status", "denied", "--note", "stopped before sending"])
        return f"{sym} was not bought: trading was stopped"
    try:
        placed = paper.submit(exact)
    except MarketError as e:
        kit.run("ticket", [*result, "--status", "failed", "--note", str(e)[:200]])
        return f"{sym} failed: {e}"
    kit.run("ticket", [*result, "--status", "placed", "--broker-id", str(placed.get("id") or "")])
    return f"ordered {ticket.get('plain')}"


def step(paper=None, source=None) -> str:
    state = load()
    if state.get("on") is not True or kit.halted():
        return ""
    cfg = kit.ensure_config()
    if cfg.get("paper") is not True or str(cfg.get("broker")).lower() != "alpaca":
        return _off("only the Alpaca paper account is allowed")
    if state.get("limits") != limits(cfg):
        return _off("the limits changed since you agreed to them; turn it on again to accept the new ones")
    paper = paper or broker.Paper()
    clock = paper.clock()
    stamp = str(clock.get("timestamp") or "")
    day, now = stamp[:10], stamp[11:16]
    if not clock.get("is_open") or len(now) != 5:
        return ""
    if day > str(state.get("until") or ""):
        return _off(f"the {DAYS}-day permission has expired")
    if state.get("day") == day or not str(cfg["no_entries_before"]) <= now <= str(cfg["no_entries_after"]):
        return ""
    account = paper.account()
    lost = float(account.get("last_equity") or 0) - float(account.get("equity") or 0)
    if lost >= float(cfg["max_daily_loss_usd"]):
        text = f"No automatic buying today: the paper account is down {lost:.2f} USD."
        _update(day=day, tries=0, last=text)
        return text
    tried = state.get("tried") == day
    tries = (int(state.get("tries") or 0) if tried else 0) + 1
    _update(tried=day, tries=tries)
    try:
        orders = _plan(state, cfg, paper, day, dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"), source)
        if orders:
            kit.run("risk", ["--orders", ORDERS, "--portfolio", PORTFOLIO, "--prices", PRICES, "--out", RISK])
    except MarketError as e:
        if tries < ATTEMPTS:
            return ""
        text = f"Automatic paper investing could not check the market today: {e}"
        _update(day=day, last=text)
        return text
    _update(day=day)
    if not orders:
        _update(last=f"{day}: nothing met every rule within the limits")
        return ""
    done = [_send(i, order, paper) for i, order in enumerate(orders, 1)]
    text = f"Automatic paper investing, {day}: " + "; ".join(done) + "."
    _update(last=text)
    return text


def _loop(say) -> None:
    while is_on():
        try:
            text = step()
            if text:
                say(text)
        except Exception as e:
            print(f"[AutoInvest] {type(e).__name__}: {e}")
        _wake.wait(EVERY)
        _wake.clear()


def ensure(say) -> bool:
    global _thread
    with _lock:
        if not is_on():
            return False
        if _thread is None or not _thread.is_alive():
            _wake.clear()
            _thread = threading.Thread(target=_loop, args=(say,), daemon=True, name="auto-invest")
            _thread.start()
        return True


def describe() -> str:
    s = load()
    last = f" Last: {s['last']}" if s.get("last") else ""
    if s.get("on") is not True:
        return "Automatic paper investing is off." + last
    where = ", ".join(s.get("symbols") or []) or "the daily market scan"
    stopped = " It is paused because trading is stopped." if kit.halted() else ""
    return f"Automatic paper investing is on until {s.get('until')}, choosing from {where}.{stopped}{last}"

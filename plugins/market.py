from core import confirm, lifecycle, specialists
from core.market import auto, broker, ideas, kit
from core.market.kit import MarketError

PLUGIN = {
    "name": "market",
    "description": (
        "The stock market specialist. mode=ask for any question about US stocks: a quote, how a "
        "stock is doing, news, earnings, finding day-trade setups, planning a trade, the odds of a "
        "trade, sizing it to the budget and checking it against the limits; pass the full question. "
        "mode=place puts a planned order that passed the risk check on screen for the user to "
        "confirm; it goes to the Alpaca paper account only after they press confirm. Use it only "
        "when the user clearly says to place or buy that order. mode=account reads the paper "
        "account, positions and open orders. mode=stop stops all trading and cancels open orders "
        "(use it at once when the user says stop trading). mode=resume allows trading again. "
        "mode=close puts closing every position on screen for confirmation. mode=ideas lists stocks worth "
        "a closer look and which rules each one meets; pass tickers to check those the user names, for "
        "example from a video, or none to scan the whole US market. mode=auto_on puts automatic "
        "investing on the paper account on screen for confirmation (tickers limit it to those stocks); "
        "mode=auto_off ends it; mode=auto_status says what it did. mode=setup says what "
        "is configured and what is missing. Real-money trading is not available."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode": {"type": "STRING", "description": "ask (default), ideas, place, account, auto_on, auto_off, "
                                                       "auto_status, stop, resume, close or setup"},
            "question": {"type": "STRING", "description": "For ask: the full question with tickers and numbers"},
            "tickers": {"type": "STRING", "description": "For ideas and auto_on: tickers separated by commas"},
            "order": {"type": "INTEGER", "description": "For place: the order number on the ticket, default 1"},
            "depth": {"type": "STRING", "description": "normal (default) or deep"},
        },
        "required": [],
    },
}


def _log(player, text: str) -> None:
    if player:
        try:
            player.write_log(text)
        except Exception:
            pass


def _ask(question: str, deep: bool, player) -> None:
    desk = specialists.desk()
    try:
        text, _ = desk.ask("market", question, deep=deep, log=lambda m: _log(player, f"SYS: {m}"))
    except Exception as e:
        _log(player, f"SYS: market failed: {e}")
        specialists.say(player, f"The market specialist could not finish ({e}). Tell the user briefly.")
        return
    specialists.present(player, "Market", question, text)


def _paper_only(cfg: dict) -> str:
    if not cfg.get("paper", True) or str(cfg.get("broker", "alpaca")).lower() != "alpaca":
        return ("Only the Alpaca paper account is enabled in Vortis. Real-money trading is switched off; "
                "set paper back to true in the trader config.")
    return ""


def _execute(index: int, fingerprint: str, player) -> str:
    if kit.halted():
        return "Trading was stopped before the confirmation; nothing was sent."
    cfg = kit.ensure_config()
    refusal = _paper_only(cfg)
    if refusal:
        return refusal
    t = kit.ticket(index)
    if not t.get("ready") or t.get("fingerprint") != fingerprint or not t.get("paper", True):
        return f"Order {index} changed or is no longer ready ({t.get('status')}); nothing was sent."
    code, out = kit.run("ticket", ["approve", "--index", str(index), "--reply", "yes"])
    if code != 0:
        return f"The approval was not recorded, nothing was sent: {out[-300:]}"
    try:
        placed = broker.Paper().submit(t["tool_input"])
    except MarketError as e:
        kit.run("ticket", ["result", "--index", str(index), "--status", "failed", "--note", str(e)[:200]])
        specialists.say(player, f"The paper order failed: {e}. Tell the user briefly.")
        return f"failed: {e}"
    oid = str(placed.get("id") or "")
    kit.run("ticket", ["result", "--index", str(index), "--status", "placed", "--broker-id", oid])
    specialists.say(player, f"The paper order is placed: {t.get('plain')}. Its status is "
                            f"{placed.get('status', 'accepted')}. Tell the user in one sentence.")
    return f"placed {oid}"


def place(index: int, player=None) -> str:
    cfg = kit.ensure_config()
    refusal = _paper_only(cfg)
    if refusal:
        return refusal
    if kit.halted():
        return "Trading is stopped. The user has to say resume trading first."
    broker.keys()
    kit.run("risk", [])
    t = kit.ticket(index)
    if not t.get("ready"):
        return f"Order {index} is not ready to place: {t.get('status')}"
    if confirm.pending_title():
        return "Another confirmation is already on screen; finish that one first."
    loss = t.get("max_loss")
    detail = (f"{t.get('plain')}. Max loss at the stop: "
              f"{'$%.2f' % loss if isinstance(loss, (int, float)) else 'unknown'}. Alpaca paper account.")
    return confirm.request("market-order", f"PAPER ORDER: {t.get('plain')}", detail,
                           lambda: _execute(index, t["fingerprint"], player))


def account() -> str:
    p = broker.Paper()
    a = p.account()
    pos = p.positions()
    orders = p.open_orders()
    held = ", ".join(f"{x.get('qty')} {x.get('symbol')} ({float(x.get('unrealized_pl') or 0):+.2f})"
                     for x in pos[:8]) or "no positions"
    return (f"Paper account: equity {float(a.get('equity') or 0):.2f} USD, cash "
            f"{float(a.get('cash') or 0):.2f} USD. Holding {held}. Open orders: {len(orders)}."
            + (" Trading is stopped." if kit.halted() else ""))


def stop() -> str:
    kit.halt(True)
    try:
        cancelled = broker.Paper().cancel_entries()
        return (f"Trading stopped and {len(cancelled)} buy order(s) cancelled. Positions are still held, "
                "with their stop-loss and target orders left in place.")
    except MarketError as e:
        return f"Trading stopped in Vortis, but cancelling at Alpaca failed: {e}"


def close_all(player=None) -> str:
    broker.keys()
    if confirm.pending_title():
        return "Another confirmation is already on screen; finish that one first."

    def go():
        closed = broker.Paper().close_all()
        specialists.say(player, f"Closed {len(closed)} paper position(s). Tell the user in one sentence.")
        return f"closed {len(closed)}"

    return confirm.request("market-close", "CLOSE ALL PAPER POSITIONS",
                           "Sells every open position on the Alpaca paper account at market.", go)


def _ideas(symbols: list[str], player) -> None:
    try:
        rows, errors = ideas.rate(symbols or ideas.scan())
    except Exception as e:
        _log(player, f"SYS: stock ideas failed: {e}")
        specialists.say(player, f"The stock check could not finish ({e}). Tell the user briefly.")
        return
    specialists.present(player, "Stock ideas", ", ".join(symbols) or "market scan",
                        f"{ideas.spoken(rows)}\n---\n{ideas.table(rows, errors)}")


def resume_auto(player) -> bool:
    return auto.ensure(lambda text: specialists.say(player, f"Tell the user briefly: {text}"))


def auto_on(symbols: list[str], player=None) -> str:
    cfg = kit.ensure_config()
    refusal = _paper_only(cfg)
    if refusal:
        return refusal
    if kit.halted():
        return "Trading is stopped. The user has to say resume trading first."
    broker.keys()
    if confirm.pending_title():
        return "Another confirmation is already on screen; finish that one first."
    agreed = auto.limits(cfg)

    def go():
        if auto.limits(kit.ensure_config()) != agreed:
            return "The limits changed before the confirmation; automatic investing stays off."
        auto.turn_on(symbols, agreed)
        resume_auto(player)
        return auto.describe()

    detail = (f"Once each trading day Vortis buys, without asking again, up to {cfg['max_trades_per_day']} stocks "
              f"that meet every rule, from {', '.join(symbols) or 'the daily market scan'}. Play money only, on "
              f"the Alpaca paper account: budget {cfg['budget']} USD, up to {cfg['max_order_usd']} USD an order and "
              f"{cfg['max_loss_per_trade_usd']} USD planned loss each, always with a stop-loss and a target. "
              f"It ends after {auto.DAYS} days.")
    return confirm.request("market-auto", "AUTOMATIC PAPER INVESTING", detail, go)


def setup() -> str:
    cfg = kit.ensure_config()
    notes = [f"Limits: budget {cfg['budget']} USD, max loss {cfg['max_loss_per_trade_usd']} USD per "
             f"trade and {cfg['max_daily_loss_usd']} USD per day, {cfg['max_trades_per_day']} trades a day."]
    try:
        broker.keys()
        notes.append("Alpaca paper keys are set.")
    except MarketError as e:
        notes.append(str(e) + ".")
    if not str(cfg.get("sec_user_agent") or "").strip():
        notes.append("SEC filings need a name and email in sec_user_agent in the trader config.")
    notes.append(f"Settings are in {kit.CONFIG}.")
    return " ".join(notes)


def run(parameters: dict, player=None, session_memory=None) -> str:
    mode = str(parameters.get("mode") or "ask").strip().lower()
    try:
        if mode == "place":
            try:
                index = max(1, int(parameters.get("order") or 1))
            except (TypeError, ValueError):
                index = 1
            return place(index, player)
        if mode == "account":
            return account()
        if mode == "stop":
            return stop()
        if mode == "resume":
            kit.halt(False)
            return "Trading is allowed again, still on the paper account and within the limits."
        if mode == "close":
            return close_all(player)
        if mode == "setup":
            return setup()
        if mode == "auto_off":
            auto.turn_off("switched off by the user")
            return "Automatic paper investing is off. Positions keep their stop-loss and target orders."
        if mode == "auto_status":
            return auto.describe()
        if mode in ("ideas", "auto_on"):
            raw = str(parameters.get("tickers") or "").strip()
            symbols = ideas.tickers(raw)
            if raw and not symbols:
                return f"I do not recognise a stock ticker in '{raw[:60]}'. Pass symbols such as NVDA."
            if mode == "auto_on":
                return auto_on(symbols, player)
            lifecycle.spawn("Stock ideas", _ideas, symbols, player=player, name="stock-ideas")
            return ("Started. " + ("Checking those stocks" if symbols else
                    "Scanning the US market, which takes a few minutes") + "; the list will be shown and "
                    "handed to you to say. Tell the user in a few words.")
    except MarketError as e:
        return f"Market: {e}"
    except Exception as e:
        return f"Market failed: {e}"
    question = str(parameters.get("question") or "").strip()
    if not question:
        return "I need the question first."
    desk = specialists.desk()
    if "market" not in desk.roster:
        return "The market specialist is not installed."
    deep = str(parameters.get("depth") or "").lower().startswith("deep")
    lifecycle.spawn("Market", _ask, question, deep, player=player, name="market")
    return ("Started. The market specialist is reading the data; the answer will be shown and handed "
            "to you to say. Tell the user in a few words that you are checking.")

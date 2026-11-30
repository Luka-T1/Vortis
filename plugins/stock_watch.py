PLUGIN = {
    "name": "stock_watch",
    "description": (
        "Live stock analysis on the screen and the TV, updating by itself: candles of today, VWAP, "
        "EMA 9 and 21, RSI, volume spikes, day range and the paper position if there is one. "
        "action=start with tickers (up to 4, the first one is the big chart); action=status reads "
        "out what the board shows now; action=show brings it back after something else covered it; "
        "action=add, remove or focus change the tickers; action=level sets a price line that is "
        "announced when crossed (name such as stop, target or alert, and price); action=stop ends it. "
        "For questions, plans and placing orders use the market tool instead; orders always go "
        "through the paper account and the on-screen confirmation."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start | status | show | add | remove | focus | level | stop"},
            "tickers": {"type": "STRING", "description": "Tickers separated by commas, for example TSLA, NVDA"},
            "interval": {"type": "NUMBER", "description": "Seconds between updates, default 5"},
            "minutes": {"type": "NUMBER", "description": "How long to keep watching, default 120"},
            "name": {"type": "STRING", "description": "For level: stop, target or alert"},
            "price": {"type": "NUMBER", "description": "For level: the price"},
        },
        "required": ["action"],
    },
}


def _publisher():
    from gui import web_hud

    box = {"id": 0}

    def publish(title: str, markup: str) -> None:
        doc = web_hud.STATE.get("doc")
        web_hud.show_doc(title, tag="MARKET", html=markup, keep=bool(doc) and doc.get("id") == box["id"])
        box["id"] = web_hud._SEQ[0]

    def visible() -> bool:
        if box["id"] == 0:
            return True
        doc = web_hud.STATE.get("doc")
        return bool(doc) and doc.get("id") == box["id"]

    return publish, visible


def _alert(player):
    def say(text: str) -> None:
        from core import specialists

        specialists.say(player, f"Market alert: {text} Tell the user in one short sentence.")

    return say


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core.market import watch
    from core.market.kit import MarketError

    action = str(parameters.get("action") or "").strip().lower()
    cur = watch.current()
    tickers = [t for t in str(parameters.get("tickers") or "").replace(";", ",").replace(" ", ",").split(",") if t]
    if action == "start":
        publish, visible = _publisher()
        try:
            w = watch.Watch(tickers, parameters.get("interval") or 5.0, parameters.get("minutes") or 120.0,
                            publish, visible, alert=_alert(player))
        except MarketError as e:
            return f"Could not start the market board: {e}."
        watch.begin(w)
        return (f"The live board for {', '.join(w.symbols)} is on the screen and refreshes every "
                f"{w.interval:g} seconds. Say one short sentence; use status when the user asks what it shows.")
    if not cur:
        return "No market board is running. Start one with the tickers."
    if action == "stop":
        cur.stop()
        return "Stopped the market board."
    if action == "status":
        return cur.report()
    if action == "show":
        publish, visible = _publisher()
        cur.publish, cur.visible = publish, visible
        publish(cur.title, cur.render())
        return "The market board is back on the screen."
    if action in ("add", "remove", "focus"):
        if not tickers:
            return "Which ticker?"
        return getattr(cur, action)(tickers[0])
    if action == "level":
        try:
            price = float(parameters.get("price"))
        except (TypeError, ValueError):
            return "I need the price for the level."
        name = str(parameters.get("name") or "alert").strip().lower() or "alert"
        cur.levels[name] = price
        cur.fired.discard(name)
        return f"The {name} line is at {price:g}; I will say when the price reaches it."
    return "action must be start, status, show, add, remove, focus, level or stop."

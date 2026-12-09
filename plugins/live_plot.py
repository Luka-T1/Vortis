PLUGIN = {
    "name": "live_plot",
    "description": (
        "Draw data that keeps changing as a live chart on the screen and on the TV, with analysis "
        "(trend, range, average, sudden jumps, repeating cycles, a short forecast). action=start "
        "with a source: cpu, ram, net (network speed), disk, battery, expr:<formula of t> for a "
        "simulation such as expr:sin(t)+0.2*noise(); several formulas can be separated by ;, or "
        "file:<path> to follow the last numbers of a growing log or csv file. action=status reads "
        "out what the chart shows right now; action=show brings the chart back after something "
        "else covered it; action=stop ends it. Use this whenever the user wants to watch values "
        "live, monitor something or see how a number changes."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start | status | show | stop"},
            "source": {"type": "STRING", "description": "cpu | ram | net | disk | battery | expr:... | file:..."},
            "title": {"type": "STRING", "description": "Title of the chart"},
            "interval": {"type": "NUMBER", "description": "Seconds between samples, default 1"},
            "window": {"type": "INTEGER", "description": "How many samples stay on the chart, default 90"},
            "minutes": {"type": "NUMBER", "description": "How long to keep running, default 15"},
            "analysis": {"type": "BOOLEAN", "description": "Show trend, average line, forecast and jumps, default true"},
        },
        "required": ["action"],
    },
}


def _publisher():
    from gui import web_hud

    box = {"id": 0}

    def publish(title: str, markup: str) -> None:
        web_hud.show_doc(title, tag="LIVE", html=markup, keep=True)
        box["id"] = web_hud._SEQ[0]

    def visible() -> bool:
        doc = web_hud.STATE.get("doc")
        return bool(doc) and doc.get("id") == box["id"] or box["id"] == 0

    return publish, visible


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import live

    action = str(parameters.get("action") or "").lower()
    cur = live.current()
    if action == "stop":
        if not cur:
            return "No live chart is running."
        cur.stop()
        return "Stopped the live chart."
    if action == "status":
        return cur.report() if cur else "No live chart is running."
    if action == "show":
        if not cur:
            return "No live chart is running."
        publish, _ = _publisher()
        publish(cur.title, cur.render())
        return "The live chart is back on the screen."
    if action != "start":
        return "action must be start, status, show or stop."
    source = str(parameters.get("source") or "").strip()
    publish, visible = _publisher()
    try:
        item = live.Live(source, str(parameters.get("title") or ""), parameters.get("interval") or 1.0,
                         parameters.get("window") or 90, float(parameters.get("minutes") or 15) * 60.0,
                         parameters.get("analysis") is not False, publish, visible)
    except Exception as e:
        return f"Could not start: {e}. Sources: {live.SOURCES}."
    live.begin(item)
    return ("The live chart is on the screen and updates every "
            f"{item.interval:g} seconds. Say one short sentence; ask me with status when the user wants "
            "to know what it shows.")

PLUGIN = {
    "name": "reports",
    "description": (
        "Read and show saved reports, summaries and briefs from their known places, and never "
        "search the disk for them. Use it for 'read the morning brief', 'what was in my summary', "
        "'show the last analysis', 'what did the operator find', 'list my reports'. action=read "
        "puts the document on the screen as cards, tables and checklists and returns its text so "
        "you can say the key points in a few sentences; action=show only draws it; action=list "
        "names what is available. query is a word from the title, 'latest', 'today' or "
        "'morning brief'; kind narrows to brief, result or report."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "read (default) | show | list"},
            "query": {"type": "STRING", "description": "Title word, latest, today or morning brief"},
            "kind": {"type": "STRING", "description": "brief | result | report (optional)"},
        },
    },
}

LIMIT = 7000


def _draw(item: dict, text: str) -> None:
    from core import reports
    from gui import web_hud

    web_hud.show_doc(item["title"], tag=item["kind"].upper(), html=reports.render(item["title"], text),
                     text=text[:4000], keep=True)


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import reports

    action = str(parameters.get("action") or "read").lower()
    kind = str(parameters.get("kind") or "").lower()
    kind = kind if kind in reports.KINDS else ""
    if action == "list":
        items = reports.catalog(kind)
        return reports.listing(items) if items else "Nothing has been saved yet."
    item = reports.find(str(parameters.get("query") or ""), kind)
    if not item:
        return "No matching report. Use action=list to see what exists."
    try:
        text = reports.read(item["path"], LIMIT * 2)
    except OSError as e:
        return f"Could not open it: {e}"
    try:
        _draw(item, text)
    except Exception as e:
        if player:
            player.write_log(f"SYS: report view failed: {e}")
    if action == "show":
        return f"Showing {item['title']} on the screen. Say one short sentence."
    body = text[:LIMIT]
    return (f"{item['title']} is on the screen. Say the key points in two or three short sentences, "
            f"not the whole text.\n\n{body}")

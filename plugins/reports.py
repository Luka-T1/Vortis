PLUGIN = {
    "name": "reports",
    "description": (
        "Read and show saved reports, summaries and briefs from their known places, and never "
        "search the disk for them. Use it for 'show the morning brief', 'read the morning brief', 'what was in my summary', "
        "'show the last analysis', 'what did the operator find', 'list my reports'. action=show "
        "puts the document on the screen as cards, tables and checklists, without speaking; "
        "action=read also returns its text and is only for when the user asks you to read it or "
        "asks what it says; action=list "
        "names what is available. query is a word from the title, 'latest', 'today' or "
        "'morning brief'; kind narrows to brief, result or report. Asking for today's or the "
        "latest brief prepares today's when it does not exist yet; an older document is never "
        "shown in its place unless the user names it."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "show (default) | read | list"},
            "query": {"type": "STRING", "description": "Title word, latest, today or morning brief"},
            "kind": {"type": "STRING", "description": "brief | result | report (optional)"},
            "language": {"type": "STRING", "description": "The language the user is speaking, for a new brief"},
        },
    },
}

LIMIT = 7000


def _draw(item: dict, text: str) -> None:
    from core import reports
    from gui import web_hud

    web_hud.show_doc(item["title"], tag=f"{item['kind'].upper()} · {reports.day(item)}",
                     html=reports.render(item["title"], text), text=text[:4000], keep=True)


def _prepare_brief(language: str, player, read: bool = False) -> str:
    """Today's brief does not exist: start it. Says plainly when it cannot."""
    try:
        from plugins import morning_brief

        job = morning_brief.start(language or "English", True, player, **({"read": True} if read else {}))
    except Exception as e:
        return (f"Today's morning brief could not be started: {e}. Tell the user plainly that it "
                "failed and why. Do not show or read an older brief instead.")
    return (f"There was no morning brief for today yet, so it is being prepared now (task {job.id}). "
            f"It is shown on the screen{' and read' if read else ''} as soon as it is ready; if it fails you will be told why. Tell the "
            "user that in one short sentence. Do not show or read an older brief instead.")


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import reports

    action = str(parameters.get("action") or "show").lower()
    kind = str(parameters.get("kind") or "").lower()
    kind = kind if kind in reports.KINDS else ""
    query = str(parameters.get("query") or "")
    if action == "list":
        items = reports.catalog(kind)
        return reports.listing(items) if items else "Nothing has been saved yet."
    item = reports.find(query, kind)
    today = reports.today()
    brief = reports.is_brief_request(query, kind)
    asks_today = any(t in query.lower() for t in reports.TODAY_WORDS)
    if (asks_today or (brief and reports.wants_current(query))) and (
            not item or reports.day(item) != today):
        # Today's (or the current brief) was asked for and nothing is from
        # today. An older document is never put up in its place.
        if brief:
            return _prepare_brief(str(parameters.get("language") or ""), player, action == "read")
        newest = item or next(iter(reports.catalog(kind)), None)
        older = (f" The newest saved one is '{newest['title']}' from {reports.day(newest)}; it was "
                 "NOT shown." if newest else "")
        ask = "that older one or " if newest else ""
        return (f"There is no {kind or 'report'} from today ({today}).{older} Tell the user so, and "
                f"ask whether they want {ask}a new one made now.")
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
    when = reports.day(item)
    dated = f" from {when}" + ("" if when == today else f" (an older one, not today's {today}; say so)")
    if action == "show":
        return f"Showing {item['title']}{dated} on the screen. Say one short sentence."
    body = text[:LIMIT]
    return (f"{item['title']}{dated} is on the screen. Say the key points in two or three short "
            f"sentences, not the whole text.\n\n{body}")

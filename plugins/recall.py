PLUGIN = {
    "name": "recall",
    "description": (
        "Search everything the user and the assistant have said in earlier conversations. Use it "
        "when the user asks what was said, decided or mentioned before: 'which book did I mention "
        "last week', 'what did we say about the business plan'. Pass a few key words, not a "
        "sentence, and days to limit how far back to look. Returns dated lines."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "query": {"type": "STRING", "description": "Key words to look for"},
            "days": {"type": "INTEGER", "description": "Only the last N days, 0 for all"},
        },
        "required": ["query"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import recall

    query = str(parameters.get("query") or "").strip()
    if not query:
        return "I need some words to look for."
    rows = recall.search(query, int(parameters.get("days") or 0))
    return recall.format_rows(rows)

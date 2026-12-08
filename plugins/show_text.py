PLUGIN = {
    "name": "show_text",
    "description": (
        "Put text on the user's screen at once: an explanation, notes, a summary, a study plan, a "
        "schedule, a checklist, a table or formulas. Use it whenever the user says write it up, "
        "put it on the screen, show me, write it out, and does not ask for a file. Write the "
        "finished text yourself in Markdown (headings, lists, tables), formulas in plain Unicode "
        "(∇f, x², √, ≤), in the session language. Never use documents or a PDF for this; "
        "documents is only for an Excel, Word or CSV file the user asked for."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "title": {"type": "STRING", "description": "Short title"},
            "text": {"type": "STRING", "description": "The full text in Markdown"},
        },
        "required": ["title", "text"],
    },
}

MAX_CHARS = 4000


def run(parameters: dict, player=None, session_memory=None) -> str:
    p = parameters or {}
    title = " ".join(str(p.get("title") or "").split())[:48] or "Notes"
    text = str(p.get("text") or "").strip()
    if not text:
        return "Nothing was shown: the text is empty. Write the text and call show_text again."
    if player is None:
        return "There is no screen to show it on."
    try:
        player.show_content(title, text[:MAX_CHARS])
    except Exception as e:
        return f"Nothing was shown: {e}"
    cut = len(text) > MAX_CHARS
    return ("It is on the screen" + (", cut to the first part; show the rest in a second call" if cut else "")
            + ". It is checked against the user's screen in a moment. Say one short sentence; do not "
              "read the text aloud unless asked.")

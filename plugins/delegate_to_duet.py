PLUGIN = {
    "name": "delegate_to_duet",
    "description": (
        "Hand a job to Claude Duet, the partner agent in the cloud, through the shared duet folder. "
        "Use it for research, anything that needs the internet, GitHub, mail or Drive, work that can "
        "wait until about 7:00 or 21:00, and work that must run while this computer is off. Do not "
        "use it for anything the user wants now, for local files and code, or for voice and screen. "
        "Give a clear description, the context, and the form the result should take."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "title": {"type": "STRING", "description": "Short name of the job"},
            "body": {"type": "STRING", "description": "What to do, the context and the wanted result form"},
            "priority": {"type": "STRING", "description": "high, normal or low"},
        },
        "required": ["title", "body"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import duet_bridge

    title = str(parameters.get("title") or "").strip()
    body = str(parameters.get("body") or "").strip()
    if not title or not body:
        return "I need a title and a description to hand over."
    priority = str(parameters.get("priority") or "normal").strip().lower()
    if priority not in duet_bridge.PRIORITIES:
        priority = "normal"
    item_id = duet_bridge.send_to_duet("request", title, body, priority=priority)
    return f"Handed to Duet as {item_id}."

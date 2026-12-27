import threading

PLUGIN = {
    "name": "delegate_to_duet",
    "description": (
        "Hand a job to Claude Duet, the partner agent in the cloud, through the shared duet folder. "
        "Use it for research, anything that needs the internet, GitHub, mail or Drive, and work that "
        "must run while this computer is off. The answer takes a few minutes when waking is set up, "
        "otherwise until about 7:00 or 21:00. For a conversation with Claude now use claude_talk. Do not "
        "use it for local files and code, or for voice and screen. "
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


def _wake(item_id: str, title: str, body: str, priority: str, player) -> None:
    from core import cloud_wake, duet_bridge

    started, note = cloud_wake.fire(item_id, title, body, priority)
    if player:
        player.write_log(f"DUET: {note}")
    if started:
        duet_bridge.expect_answer()
        return
    say = getattr(player, "request_say", None)
    if callable(say):
        say(f"Tell the user in one short sentence, in their language: {note} "
            "The request is saved and Duet reads it at about 7:00 or 21:00.")


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import cloud_wake, duet_bridge

    title = str(parameters.get("title") or "").strip()
    body = str(parameters.get("body") or "").strip()
    if not title or not body:
        return "I need a title and a description to hand over."
    priority = str(parameters.get("priority") or "normal").strip().lower()
    if priority not in duet_bridge.PRIORITIES:
        priority = "normal"
    item_id = duet_bridge.send_to_duet("request", title, body, priority=priority)
    if not cloud_wake.configured():
        return f"Handed to Duet as {item_id}. Duet reads it at about 7:00 or 21:00."
    threading.Thread(target=_wake, args=(item_id, title, body, priority, player),
                     daemon=True, name="duet-wake").start()
    return f"Handed to Duet as {item_id}. Duet is being woken now; the answer usually takes a few minutes."

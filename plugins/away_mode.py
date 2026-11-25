PLUGIN = {
    "name": "away_mode",
    "description": (
        "Away mode. Turns on by itself when the Windows session is locked and off when it is "
        "unlocked, then you get a short catch-up of what came in. Use on when the user says they "
        "are leaving or stepping away (lock true also locks the PC), off when they say they are "
        "back, status to say what is waiting. Never uses a camera."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "on | off | status"},
            "lock": {"type": "BOOLEAN", "description": "Also lock the computer (on only)"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import away, first_steps, hold

    action = str(parameters.get("action") or "status").strip().lower()
    try:
        if action == "on":
            away.enter(manual=True)
            first_steps.mark("away")
            locked = bool(parameters.get("lock")) and away.lock_workstation()
            return ("Away mode is on" + (" and the computer is locked" if locked else "")
                    + ". Reminders and messages are held for a catch-up when the user is back. "
                    "Say a brief goodbye.")
        if action == "off":
            text = away.leave()
            if text is None:
                return "Away mode was not on."
            return text
        st = away.status()
        items = hold.pending()
        head = (f"Away mode is on, for {st['minutes']} minutes." if st["active"]
                else "Away mode is off.")
        return head + (f" Waiting for catch-up:\n{hold.describe(items)}" if items else " Nothing is waiting.")
    except Exception as e:
        return f"Away mode failed: {e}"

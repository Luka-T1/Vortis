PLUGIN = {
    "name": "work_mode",
    "description": (
        "Switch how the assistant behaves for a while. study ('uđi u režim učenja', 'učim'): explains "
        "step by step, holds new messages, no news or check-ins. work ('režim rada', 'radim'): short "
        "answers, holds new messages. rest ('odmaram', 'režim odmora'): relaxed, no talk of tasks. "
        "Reminders and calendar events are said in every mode. on needs mode, and minutes when the user "
        "says how long; off ends it ('izađi iz režima', 'gotov sam sa učenjem') and gives what came in; "
        "status tells the mode, the time in it and today's totals. For a countdown with breaks use "
        "pomodoro, for a single rule use session_rules."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["on", "off", "status"]},
            "mode": {"type": "STRING", "enum": ["study", "work", "rest"], "description": "For on"},
            "minutes": {"type": "INTEGER", "description": "For on: end by itself after this many minutes"},
        },
        "required": ["action"],
    },
}


def _held(items: list) -> str:
    from core import hold

    return f" Came in meanwhile, tell the user briefly:\n{hold.describe(items)}" if items else ""


def run(parameters: dict, player=None, session_memory=None) -> str:
    from datetime import date

    from core import modes, srs

    p = parameters or {}
    action = str(p.get("action") or "status").strip().lower()
    try:
        if action == "on":
            key = str(p.get("mode") or "").strip().lower()
            if key not in modes.MODES:
                return "Which mode: study, work or rest?"
            minutes = max(0, min(modes.MAX_MINUTES, int(p.get("minutes") or 0)))
            items = modes.enter(key, minutes)
            text = f"The {key} mode is on" + (f" for {minutes} minutes." if minutes else " until the user ends it.")
            if "message" in modes.MODES[key].holds:
                text += " New messages wait until it ends; reminders and events are still said."
            if key == "study" and srs.brief_line():
                text += f" {srs.brief_line()} Offer to go through them."
            return text + " Confirm in a few words." + _held(items)
        if action == "off":
            ended = modes.leave()
            if ended is None:
                return "No mode was on."
            mode, minutes, items = ended
            return f"The {mode.key} mode is off after {minutes} minutes." + (_held(items) or " Nothing was held.")
        if action == "status":
            st = modes.status()
            text = (f"The {st['mode']} mode is on for {st['minutes']} minutes"
                    + (f", {st['left']} left." if st["left"] else ".")) if st["mode"] else "No mode is on."
            today = modes.minutes_on(date.today())
            return text + (" Today: " + ", ".join(f"{k} {v} min" for k, v in today.items()) + "." if today else "")
        return "action must be on, off or status."
    except Exception as e:
        return f"The mode could not be changed: {e}"

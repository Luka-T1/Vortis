PLUGIN = {
    "name": "pomodoro",
    "description": (
        "Pomodoro timer and focus mode. start: work rounds with breaks (default 25 minutes work, "
        "5 minutes break, 4 rounds); focus: one quiet block of N minutes without rounds. While "
        "working, reminders and check-ins are held and told at the break. Also stop, skip (end "
        "the current phase now) and status (time left, rounds done today)."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start | focus | stop | skip | status"},
            "task": {"type": "STRING", "description": "What the user is working on"},
            "work_minutes": {"type": "INTEGER", "description": "Work length, or the focus block length"},
            "break_minutes": {"type": "INTEGER", "description": "Short break length"},
            "rounds": {"type": "INTEGER", "description": "Number of work rounds"},
        },
        "required": ["action"],
    },
}


def _announcer(player):
    def announce(text: str) -> None:
        from core import away, hold

        if away.active():
            hold.add(text, "Pomodoro")
            return
        say = getattr(player, "request_say", None) if player else None
        if callable(say):
            say(f"[POMODORO] Nobody asked just now. Tell the user in English, in one or two "
                f"short sentences: {text}")
        if player:
            try:
                player.write_log(f"SYS: pomodoro: {text.splitlines()[0]}")
            except Exception:
                pass
    return announce


def _status_text(st: dict) -> str:
    if not st.get("running"):
        return f"No timer is running. Pomodoros finished today: {st['today']}."
    what = "focus block" if st["focus_only"] else f"{st['phase']}, round {st['round']} of {st['cycles']}"
    task = f" on {st['task']}" if st["task"] else ""
    return (f"Running {what}{task}: {st['left_min']} min {st['left_sec']} s left. "
            f"Finished today: {st['today']}.")


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import first_steps, focus

    action = str(parameters.get("action") or "status").strip().lower()
    t = focus.timer()
    try:
        if action in ("start", "focus"):
            t.announce = _announcer(player)
            only = action == "focus"
            work = parameters.get("work_minutes") or (50 if only else 25)
            st = t.start(parameters.get("task") or "", work=work,
                         short=parameters.get("break_minutes") or 5,
                         cycles=parameters.get("rounds") or 4, focus_only=only)
            first_steps.mark("pomodoro")
            if only:
                return f"Focus mode on for {work} minutes; reminders are held until it ends."
            return (f"Pomodoro started: {st['left_min']} minutes of work, round 1 of {st['cycles']}. "
                    "Reminders are held until the break.")
        if action == "stop":
            return "Timer stopped." if t.stop() else "No timer was running."
        if action == "skip":
            if not t.status().get("running"):
                return "No timer is running."
            return "Skipped. " + _status_text(t.skip())
        return _status_text(t.status())
    except Exception as e:
        return f"The timer failed: {e}"

import threading

PLUGIN = {
    "name": "study",
    "description": (
        "Study mode for any subject: maths, psychology, history, engineering. Use it when the user "
        "wants something explained, wants to learn a topic, or says 'explain it to me step by step', "
        "'study mode', 'teach me'. Action start builds a step-by-step lesson with a picture, chart, "
        "diagram or short animation for each step, shown on the screen; give the topic and, when "
        "the user studies from a document on screen, its key content as material. Then next, back "
        "and repeat move through the steps, and end closes the lesson. Set deep true for hard "
        "material that needs the strongest model."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["start", "next", "back", "repeat", "end"]},
            "topic": {"type": "STRING", "description": "For start: what to learn"},
            "material": {"type": "STRING", "description": "For start: the user's own material or notes, if any"},
            "steps": {"type": "INTEGER", "description": "For start: number of steps, 3 to 8"},
            "deep": {"type": "BOOLEAN", "description": "For start: hard material"},
        },
        "required": ["action"],
    },
}


def _say(player, text: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(text)


def _log(player, text: str) -> None:
    if player:
        try:
            player.write_log(text)
        except Exception:
            pass


def _build(p: dict, player) -> None:
    from core import study

    try:
        lesson = study.make(str(p.get("topic") or ""), str(p.get("material") or ""),
                            int(p.get("steps") or 5), bool(p.get("deep")))
    except Exception as e:
        _log(player, f"SYS: study: lesson failed: {e}")
        _say(player, f"The lesson could not be prepared ({str(e)[:120]}). Tell the user in one short "
                     "sentence and offer to explain it directly instead.")
        return
    study.set_lesson(lesson)
    _say(player, study.show(player, lambda m: _log(player, m)))


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import study

    p = parameters or {}
    action = str(p.get("action") or "").lower()
    try:
        if action == "start":
            if not str(p.get("topic") or "").strip():
                return "I need the topic to teach."
            threading.Thread(target=_build, args=(dict(p), player), daemon=True, name="study").start()
            return ("The lesson is being prepared; the first step will be handed to you when it is on "
                    "the screen. Tell the user in a few words that you are preparing it.")
        if action in ("next", "back"):
            if not study.current():
                return "No lesson is open. Start one with action start."
            if study.move(1 if action == "next" else -1) is None:
                return ("That was the last step; give a short recap." if action == "next"
                        else "This is the first step.")
            return study.show(player, lambda m: _log(player, m))
        if action == "repeat":
            return study.show(player, lambda m: _log(player, m))
        if action == "end":
            study.end()
            return "Lesson closed."
        return "action must be start, next, back, repeat or end."
    except Exception as e:
        return f"Study mode failed: {e}"

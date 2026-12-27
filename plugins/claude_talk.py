from core import lifecycle

PLUGIN = {
    "name": "claude_talk",
    "description": (
        "Talk to Claude for the user, in one lasting conversation that Claude remembers. Use it for 'pitaj "
        "Claude-a', 'reci Claude-u', 'nastavi sa Claude-om', 'ask Claude', and for follow-ups to Claude's last "
        "answer. Claude can read files, run commands, and use the calendar, Todoist and Drive; it can list new "
        "mail, and open a mail only when the user asks for that mail. Pass the user's own words, complete. It "
        "returns at once; the answer is shown and handed to you to say. For work that must go on while this "
        "computer is off use delegate_to_duet."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "message": {"type": "STRING", "description": "What the user said to Claude, complete"},
            "new": {"type": "BOOLEAN", "description": "True only when the user asks for a new conversation"},
            "deep": {"type": "BOOLEAN", "description": "True only when the user asks for the strongest model"},
        },
        "required": ["message"],
    },
}


def _say(player, instruction: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(instruction)


def _work(message: str, fresh: bool, deep: bool, player) -> None:
    from core import claude_talk

    def log(text: str) -> None:
        if player:
            player.write_log(text)

    try:
        if fresh:
            claude_talk.new()
        answer = claude_talk.ask(message, deep, log)
    except Exception as e:
        job = lifecycle.current()
        if job is not None and job.cancelled:
            return
        log(f"SYS: Claude: {type(e).__name__}: {str(e)[:160]}")
        hint = (" It is not signed in: the user should run claude in a terminal and use /login."
                if getattr(e, "auth", False) else "")
        _say(player, f"Claude did not answer.{hint} Tell the user briefly, in their language.")
        return
    spoken, _, detail = answer.partition("\n---")
    if player and (detail.strip() or len(spoken) > 400):
        try:
            player.show_content("Claude", detail.strip() or spoken)
        except Exception:
            pass
    _say(player, "Claude answered. Say this to the user now, naturally, in the language it is written in, "
                 f"without adding to it: {spoken.strip()[:900]}")


def run(parameters: dict, player=None, session_memory=None) -> str:
    message = str(parameters.get("message") or "").strip()
    if not message:
        return "I need the message for Claude first."
    fresh, deep = parameters.get("new") is True, parameters.get("deep") is True
    from core import confirm, usage

    def start() -> str:
        lifecycle.spawn("Claude", _work, message, fresh, deep, player=player, name="claude-talk")
        return "Passed to Claude. Tell the user in a few words; the answer will be handed to you."

    model = "opus" if deep else "sonnet"
    tokens = usage.estimate("talk", model)
    if usage.over_budget(tokens):
        return confirm.request("claude-budget", "CLAUDE: dnevni limit je potrošen",
                               f"{message[:160]}\nPotrošeno danas: {usage.pretty(usage.spent_today())} tokena. "
                               "Potvrdi ako ipak hoćeš da pitaš.", start)
    return usage.gate("talk", model, tokens, message, start)

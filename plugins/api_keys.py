PLUGIN = {
    "name": "api_keys",
    "description": (
        "The API key wizard for the backup models DeepSeek, Groq and OpenRouter. Use action=open for "
        "'otvori čarobnjak za ključeve', 'dodaj API ključ', 'podesi DeepSeek', 'add an API key': it opens a "
        "window on the computer where the user pastes the key alone. Use action=status for 'koji ključevi "
        "nedostaju', 'which keys are set'; it returns names only. NEVER ask the user to say, type or send you "
        "a key, never read one from the screen or the clipboard, and never repeat one."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["open", "status"]},
            "service": {"type": "STRING", "enum": ["deepseek", "groq", "openrouter"],
                        "description": "Open at this service; leave out to start at the first missing key"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        from core import key_wizard

        if str(parameters.get("action") or "").lower() != "open":
            return key_wizard.status()
        show = getattr(player, "show_key_wizard", None)
        if show is None:
            return "Čarobnjak za ključeve se otvara samo u Vortis prozoru na računaru."
        rung = str(parameters.get("service") or "").lower()
        show(rung if rung in key_wizard.BY_RUNG else "")
        return "Otvaram čarobnjak za ključeve na računaru. Ključ nalepi tamo, nemoj da ga izgovaraš."
    except Exception as exc:
        return f"Čarobnjak za ključeve nije uspeo da se otvori ({type(exc).__name__})."

PLUGIN = {
    "name": "session_rules",
    "description": (
        "Keep the user's standing instructions for this session so they hold on every turn, after "
        "reconnects and after a restart. Call action add whenever the user tells you how to behave "
        "from now on, in any language: 'stay quiet until I tell you', 'correct me only when I am wrong', "
        "'explain step by step', 'answer only when I ask'. Write the rule as one clear sentence "
        "in English. Set quiet true when the rule means staying silent until asked. Action "
        "language for 'let's work in Serbian this session' or 'switch back to English' (language: "
        "Serbian, English, ...). Add permanent true when the user wants the language kept "
        "from now on ('speak Serbian from now on', 'switch language to German', 'always speak "
        "Serbian'); then the choice survives restarts. Language 'auto' for 'answer in the language I "
        "write or speak' ('odgovaraj na jeziku na kom ti pišem'); it stays on until a language is "
        "chosen. Action remove when a rule is dropped ('you can talk again' "
        "also sets quiet false through action quiet_off), clear to drop all rules. Call quiet_on or quiet_off only when the user asks for "
        "silence or ends it, never between turns on your own. Action list to read "
        "them. Rules last for this session only."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["add", "remove", "clear", "list", "language",
                                                  "quiet_on", "quiet_off"]},
            "rule": {"type": "STRING", "description": "For add: the rule. For remove: its number or a word from it"},
            "quiet": {"type": "BOOLEAN", "description": "For add: true when the rule means stay silent until asked"},
            "language": {"type": "STRING", "description": "For language: the language to speak (name or code, e.g. Serbian, sr, German), or auto"},
            "permanent": {"type": "BOOLEAN", "description": "For language: true to keep it as the standing language across restarts"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import session_rules as sr

    p = parameters or {}
    action = str(p.get("action") or "").lower()
    try:
        if action == "add":
            rule = str(p.get("rule") or "").strip()
            if not rule and p.get("quiet") is None:
                return "I need the rule itself."
            rules = sr.add(rule, p.get("quiet") if isinstance(p.get("quiet"), bool) else None)
            return f"Rule kept for this session ({len(rules)} active). Follow it from now on; confirm in a few words."
        if action == "remove":
            if sr.remove(str(p.get("rule") or "")):
                return "Rule dropped."
            return "No rule matched that."
        if action == "clear":
            sr.clear()
            return "All session rules cleared."
        if action == "quiet_on":
            if sr.quiet():
                return "Quiet mode is already on. Do not call this again."
            sr.set_quiet(True)
            return "Quiet mode on for this session."
        if action == "quiet_off":
            if not sr.quiet():
                return "Quiet mode is already off. Do not call this again."
            sr.set_quiet(False)
            return "Quiet mode off."
        if action == "language":
            lang = str(p.get("language") or "").strip()
            if not lang:
                return "Which language?"
            if sr.is_auto(lang):
                sr.set_following(True)
                return "From now on answer in the language the user writes or speaks. Confirm in a few words."
            if p.get("permanent") is True:
                sr.set_following(False)
                stored = sr.set_default_language(lang)
                sr.set_language("default")
                return f"From now on speak {stored}, kept across restarts. Confirm in a few words."
            sr.set_language(lang)
            return f"From now on speak {sr.language()} for this session."
        if action == "list":
            st = sr.state()
            if not st["rules"] and not st["language"] and not st["quiet"] and not sr.following():
                return "No session rules are set."
            lines = [f"{i}. {r}" for i, r in enumerate(st["rules"], 1)]
            if st["quiet"]:
                lines.append("Quiet mode is on.")
            if st["language"]:
                lines.append(f"Language: {st['language']}.")
            elif sr.following():
                lines.append("Language: the one the user writes or speaks.")
            return "\n".join(lines)
        return "action must be add, remove, clear, list, language, quiet_on or quiet_off."
    except Exception as e:
        return f"Could not change the session rules: {e}"

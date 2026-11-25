PLUGIN = {
    "name": "voice_routine",
    "description": (
        "Create a routine or reminder from one spoken sentence, for example 'remind me every "
        "weekday at 8:30 to check the build', 'every 30 minutes between 9 and 17 remind me to "
        "drink water', 'when you start tell me the weather' or 'on the 1st of every month remind "
        "me to pay rent'. Pass the user's whole sentence, in English. To list, change, switch off "
        "or delete routines use the routines tool instead."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "sentence": {"type": "STRING", "description": "The user's full request, translated to English"},
        },
        "required": ["sentence"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    sentence = str(parameters.get("sentence") or "").strip()
    if not sentence:
        return "Tell the user you need the routine in one sentence: what and when."
    try:
        from actions.routines import routines
        from core import first_steps
        from core.routine_parse import parse_with_model

        spec = parse_with_model(sentence)
        if not spec.get("when"):
            return "Ask the user when it should happen: a time, days, an interval, or at startup."
        if not str(spec.get("text") or "").strip():
            return "Ask the user what the routine should do or say."
        args = {k: v for k, v in spec.items() if k != "when"}
        args["action"] = "add"
        result = routines(args, player)
        if "id=" in result:
            first_steps.mark("routine")
        if player:
            try:
                player.write_log(f"SYS: routine from voice: {spec.get('name')}")
            except Exception:
                pass
        return result
    except Exception as e:
        return f"The routine could not be created: {e}"

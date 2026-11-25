import threading

PLUGIN = {
    "name": "health_log",
    "description": (
        "Basic health tracking. Actions: 'water' logs millilitres drunk (a glass is 250); 'meal' logs "
        "what the user ate, with kcal if they said it, otherwise it is estimated; 'undo' removes the "
        "last meal; 'today' gives water and calories so far against the goals; 'goal' sets water_goal "
        "(ml) or kcal_goal; 'fridge' sets what is in the fridge (mode replace, add or remove); "
        "'dinner' suggests a dinner from the fridge within today's calories, shown on screen. Use for "
        "'I drank a glass of water', 'I had a burek', 'how am I doing today', 'what can I cook'."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "water, meal, undo, today, goal, fridge or dinner"},
            "amount": {"type": "INTEGER", "description": "Millilitres for water, kcal for meal, value for goal"},
            "text": {"type": "STRING", "description": "Meal description, goal name, or fridge items separated by commas"},
            "mode": {"type": "STRING", "description": "For fridge: replace, add or remove"},
        },
        "required": ["action"],
    },
}


def _say(player, text: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(text)


def _dinner(player) -> None:
    from core import health, llm_cli

    try:
        text = llm_cli.ask(health.dinner_prompt(health.fridge(), health.summary()["kcal_left"]), timeout=120)
    except Exception as e:
        _say(player, f"The dinner idea failed ({e}). Tell the user briefly.")
        return
    spoken, _, detail = text.partition("\n---")
    if player:
        try:
            player.show_content("Dinner", detail.strip() or text)
        except Exception:
            pass
    _say(player, f"The dinner idea is on the screen. Say this to the user: {spoken.strip()}")


def _estimate(meal: str) -> int:
    from core import health, llm_cli

    data = llm_cli.ask_json(health.kcal_prompt(meal), timeout=60)
    return int(data["kcal"])


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import health, shopping

    action = str(parameters.get("action") or "").strip().lower()
    amount = parameters.get("amount")
    text = str(parameters.get("text") or "").strip()
    try:
        if action == "water":
            total = health.add_water(int(amount or 250))
            return f"Logged. {total} ml today."
        if action == "meal":
            if not text:
                return "What did the user eat?"
            kcal = int(amount) if amount else _estimate(text)
            total = health.add_meal(text, kcal)
            s = health.summary()
            return f"Logged {text}, about {kcal} kcal. {total} of {s['kcal_goal']} kcal today."
        if action == "undo":
            name = health.undo_meal()
            return f"Removed {name}." if name else "No meal logged today."
        if action == "today":
            return health.spoken()
        if action == "goal":
            health.set_goal(text or "water_goal", int(amount or 0))
            return "Goal saved."
        if action == "fridge":
            items = health.set_fridge(shopping.split_items(text), str(parameters.get("mode") or "replace"))
            return f"Fridge: {', '.join(items)}." if items else "The fridge list is empty."
        if action == "dinner":
            threading.Thread(target=_dinner, args=(player,), daemon=True, name="dinner").start()
            return "Working on a dinner idea. Tell the user in a few words."
    except Exception as e:
        return f"Health log failed: {e}"
    return "Unknown action. Use water, meal, undo, today, goal, fridge or dinner."

PLUGIN = {
    "name": "claude_usage",
    "description": (
        "Tell the user how many tokens of their Claude limit Vortis has used in the last 24 hours "
        "and which feature used them. Use it when they ask about token use, limits or cost."),
    "parameters": {"type": "OBJECT", "properties": {}},
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import usage

    return usage.summary()

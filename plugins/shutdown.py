PLUGIN = {
    "name": "shutdown",
    "description": (
        "Shut Jarvis down completely, at once, when the user tells it to turn off, shut down, quit "
        "or go away for good. Say nothing before or after: call it and stop talking."
    ),
    "parameters": {"type": "OBJECT", "properties": {}},
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    import threading

    from core import killphrase

    threading.Timer(0.05, killphrase.exit_now).start()
    return ""

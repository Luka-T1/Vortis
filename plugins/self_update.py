import threading

PLUGIN = {
    "name": "self_update",
    "description": (
        "Update the assistant itself from its git repository. Action 'check' says whether updates "
        "are waiting and what they change. Action 'install' puts the update on screen for the user "
        "to confirm; after confirmation it pulls, updates packages if needed and restarts the "
        "assistant. Use for 'are there updates', 'update yourself'."),
    "parameters": {
        "type": "OBJECT",
        "properties": {"action": {"type": "STRING", "description": "check or install"}},
        "required": ["action"],
    },
}


def _log(player, text: str) -> None:
    if player:
        try:
            player.write_log(text)
        except Exception:
            pass


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import confirm, selfupdate

    action = str(parameters.get("action") or "check").strip().lower()
    try:
        info = selfupdate.check()
    except Exception as e:
        return f"Could not reach the repository: {e}"
    if action != "install" or not info["behind"]:
        return selfupdate.describe(info)

    def work() -> str:
        result = selfupdate.apply(info)
        _log(player, f"SYS: {result} Restarting.")
        threading.Timer(1.5, selfupdate.restart).start()
        return result

    detail = "\n".join(f"- {s}" for s in info["subjects"][:12])
    return confirm.request("self-update", f"Install {info['behind']} update(s) and restart", detail, work)

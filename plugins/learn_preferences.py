from core import lifecycle

PLUGIN = {
    "name": "learn_preferences",
    "description": (
        "Learn the user's lasting preferences from recent conversations. It reads the last days of "
        "conversation, proposes additions or removals for the user's profile and shows them on screen; "
        "nothing changes until the user confirms on the HUD. Works in the background. Use at the end "
        "of a session, or for 'what have you learned about me', 'remember how I like things', "
        "'update my profile'."),
    "parameters": {
        "type": "OBJECT",
        "properties": {"days": {"type": "INTEGER", "description": "How many recent days to read, default 2"}},
    },
}

_busy = {"on": False}


def _say(player, text: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(text)


def _work(days: int, player) -> None:
    from core import confirm, prefs_learn

    try:
        changes = prefs_learn.propose(days)
        if not changes["add"] and not changes["remove"]:
            _say(player, "Nothing new worth adding to the user's profile was found. Tell them in one sentence.")
            return
        detail = prefs_learn.render(changes)
        if player:
            try:
                player.show_content("Profile changes", detail)
            except Exception:
                pass
        msg = confirm.request("profile-learn", "Update your profile", detail,
                              lambda: prefs_learn.apply(changes))
        _say(player, f"{len(changes['add'])} addition(s) and {len(changes['remove'])} removal(s) for the "
                     f"profile are on screen. {msg}")
    except Exception as e:
        _say(player, f"Learning preferences failed ({e}). Tell the user briefly.")
    finally:
        _busy["on"] = False


def run(parameters: dict, player=None, session_memory=None) -> str:
    if _busy["on"]:
        return "Already working on it."
    _busy["on"] = True
    days = max(1, min(14, int(parameters.get("days") or 2)))
    lifecycle.spawn("Learning preferences", _work, days, player=player, name="learn-prefs")
    return "Reading recent conversations. Tell the user in a few words that you are on it."

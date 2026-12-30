"""Lock the assistant itself with the user's PIN (core/inputlock, gui/lock_screen)."""

PLUGIN = {
    "name": "lock_vortis",
    "description": (
        "Lock the assistant itself: its window is covered and it stops listening to this PC until "
        "the user types their PIN on the lock screen. 'lock' for 'lock yourself', 'zaključaj se', "
        "'zaključaj Vortisa'; 'set_pin' opens the window where the user types a new PIN; 'status' "
        "says whether a PIN is set. Never ask for the PIN by voice and never repeat one. To lock "
        "Windows use computer_settings, to lock when the user walks away use face_lock."),
    "parameters": {
        "type": "OBJECT",
        "properties": {"action": {"type": "STRING", "enum": ["lock", "set_pin", "status"]}},
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import inputlock

    action = str((parameters or {}).get("action") or "status").strip().lower()
    try:
        if action == "lock":
            if inputlock.lock_now():
                return "Locked. The PIN on the lock screen opens it."
            action = "set_pin"
        if action == "set_pin":
            show = getattr(player, "show_pin_setup", None) if player else None
            if not callable(show):
                return "The PIN is set in SETUP, UNLOCK PIN."
            show()
            return "The PIN window is open. The user types the PIN there, not by voice."
        return "A PIN is set." if inputlock.has_pin() else "No PIN is set yet."
    except Exception as e:
        return f"The lock did not work: {e}"

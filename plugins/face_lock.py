import threading

PLUGIN = {
    "name": "face_lock",
    "description": (
        "Face Lock with the PC webcam (never the TV camera). Action 'enroll' learns the user's face: "
        "tell them to look at the webcam for a few seconds. 'on' starts watching: when the user has "
        "been away for two minutes the assistant stops taking input from this PC (microphone, typing, "
        "dashboard) until it sees them again or they type their PIN (lock_vortis), and when someone else sits at it the PC also locks. "
        "'off' stops it and unlocks input. 'check' "
        "says whether the user is at the PC now. 'forget' deletes the stored face. Use for 'lock the "
        "PC when I leave', 'face lock on', 'learn my face'."),
    "parameters": {
        "type": "OBJECT",
        "properties": {"action": {"type": "STRING", "description": "enroll, on, off, check, status or forget"}},
        "required": ["action"],
    },
}


def _say(player, text: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(text)


def _log_fn(player):
    def log(text: str) -> None:
        if player:
            try:
                player.write_log(text)
            except Exception:
                pass
    return log


def _enroll(lock, player) -> None:
    try:
        n = lock.enroll()
        _say(player, f"Face Lock learned the user's face from {n} pictures. Tell them briefly and offer to turn it on.")
    except Exception as e:
        _say(player, f"Face enrolment failed: {e}. Tell the user briefly.")


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import face_lock

    action = str(parameters.get("action") or "status").strip().lower()
    lock = face_lock.instance(_log_fn(player))
    try:
        if action == "enroll":
            threading.Thread(target=_enroll, args=(lock, player), daemon=True, name="face-enroll").start()
            return "Learning the face now. Tell the user to look at the webcam for about five seconds."
        if action == "on":
            lock.arm()
            return "Face Lock is on. The PC locks when the user leaves or someone else sits down."
        if action == "off":
            lock.disarm()
            return "Face Lock is off."
        if action == "check":
            seen = lock.look()
            return {"owner": "The user is at the PC.", "stranger": "Someone else is at the PC.",
                    "none": "Nobody is in front of the webcam."}[seen]
        if action == "forget":
            lock.disarm()
            lock.forget()
            return "The face template is cleared."
        if action == "status":
            enrolled = "enrolled" if lock.owner() else "not enrolled"
            return f"Face Lock is {'on' if lock.armed else 'off'}; face {enrolled}."
    except Exception as e:
        return f"Face Lock: {e}"
    return "Unknown action. Use enroll, on, off, check, status or forget."

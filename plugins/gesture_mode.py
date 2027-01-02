PLUGIN = {
    "name": "gesture_mode",
    "description": (
        "Switch what hand gestures control. Use when the user says things like 'hands on Inventor', "
        "'gestures for desktop', 'air mouse', 'hands on the HUD' or 'gestures automatic' (in any language). "
        "mode: hud (reticle and radial menu on the HUD), desktop (air mouse over Windows), "
        "inventor (a pinched hand turns the Inventor model, two hands apart or together zoom it, two hands moving the "
        "same way slide it) or auto "
        "(follow the window in front). air_mouse turns the desktop cursor control on or off. "
        "power: on starts the hand tracking camera, off stops it ('turn gestures on', 'gestures off'); the camera is off "
        "until gestures are asked for and switches itself off when no hand is seen for a while. "
        "A voice command always wins over a gesture. help=true shows the page of gestures: show help only "
        "when explicitly asked (the user asks what the gestures are, which gesture does what, or how to use "
        "the air mouse). Never show it by yourself after switching a mode or turning the air mouse on."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode": {"type": "STRING", "enum": ["hud", "desktop", "inventor", "auto"]},
            "power": {"type": "STRING", "enum": ["on", "off"]},
            "air_mouse": {"type": "STRING", "enum": ["on", "off"]},
            "help": {"type": "BOOLEAN", "description": "Show the menu of every gesture and what it does"},
        },
        "required": [],
    },
}

_NAMES = {"hud": "HUD", "desktop": "desktop", "inventor": "Inventor"}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core.gesture_modes import hands, router, set_mode

    mode = str(parameters.get("mode") or "").lower()
    air = str(parameters.get("air_mouse") or "").lower()
    power = str(parameters.get("power") or "").lower()
    r = router()
    if power == "off":
        r.air_mouse = False
        return "Hand gestures are off." if hands(False) else "Hand gestures are not available on this computer."
    if parameters.get("help"):
        try:
            from core import gesture_help

            gesture_help.show()
        except Exception as e:
            return f"Could not show the gesture menu: {e}"
        from core import session_rules

        return "Gestovi su na ekranu." if session_rules.is_serbian() else "The gestures are on the screen."
    if mode:
        try:
            set_mode(mode)
        except ValueError:
            return f"Unknown mode {mode}."
    if power == "on" and not hands(True):
        return "Hand gestures are not available on this computer."
    if air in ("on", "off"):
        r.air_mouse = air == "on"
        if r.air_mouse and not mode:
            set_mode("desktop")
    try:
        from core.hud_state import STATE

        STATE.merge("hands", mode=r.mode)
        STATE.toast(f"GESTOVI · {_NAMES[r.mode].upper()}")
    except Exception:
        pass
    where = "follows the foreground window" if not r.sticky else "locked"
    mouse = ", air mouse on" if r.air_mouse else ""
    return f"Gestures control {_NAMES[r.mode]} ({where}){mouse}."

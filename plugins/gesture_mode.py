PLUGIN = {
    "name": "gesture_mode",
    "description": (
        "Switch what hand gestures control. Use when the user says things like 'hands on Inventor', "
        "'gestures for desktop', 'air mouse', 'hands on the HUD' or 'gestures automatic' (in any language). "
        "mode: hud (reticle and radial menu on the HUD), desktop (air mouse over Windows), "
        "inventor (fist orbits, pinch pans, two hands zoom the Inventor model) or auto "
        "(follow the window in front). air_mouse turns the desktop cursor control on or off. "
        "A voice command always wins over a gesture. help=true shows the menu of gestures: use it "
        "when the user asks what the gestures are, which gesture does what, or how to use the air mouse."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode": {"type": "STRING", "enum": ["hud", "desktop", "inventor", "auto"]},
            "air_mouse": {"type": "STRING", "enum": ["on", "off"]},
            "help": {"type": "BOOLEAN", "description": "Show the menu of every gesture and what it does"},
        },
        "required": [],
    },
}

_NAMES = {"hud": "HUD", "desktop": "desktop", "inventor": "Inventor"}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core.gesture_modes import router, set_mode

    mode = str(parameters.get("mode") or "").lower()
    air = str(parameters.get("air_mouse") or "").lower()
    r = router()
    if parameters.get("help"):
        try:
            from core import gesture_help

            gesture_help.show()
        except Exception as e:
            return f"Could not show the gesture menu: {e}"
        return "The gesture menu is on the screen. Say one short sentence about it."
    if mode:
        try:
            set_mode(mode)
        except ValueError:
            return f"Unknown mode {mode}."
    if air in ("on", "off"):
        r.air_mouse = air == "on"
        if r.air_mouse and not mode:
            set_mode("desktop")
        if r.air_mouse:
            try:
                from core import gesture_help

                gesture_help.show(once=True)
            except Exception:
                pass
    try:
        from core.hud_state import STATE

        STATE.merge("hands", mode=r.mode)
        STATE.toast(f"GESTOVI · {_NAMES[r.mode].upper()}")
    except Exception:
        pass
    where = "follows the foreground window" if not r.sticky else "locked"
    mouse = ", air mouse on" if r.air_mouse else ""
    return f"Gestures control {_NAMES[r.mode]} ({where}){mouse}."

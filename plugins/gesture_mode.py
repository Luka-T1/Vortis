PLUGIN = {
    "name": "gesture_mode",
    "description": (
        "Switch what hand gestures control. Use when the user says things like 'ruke na Inventor', "
        "'gestovi za desktop', 'vazdušni miš', 'ruke na HUD' or 'gestovi automatski'. "
        "mode: hud (reticle and radial menu on the HUD), desktop (air mouse over Windows), "
        "inventor (fist orbits, pinch pans, two hands zoom the Inventor model) or auto "
        "(follow the window in front). air_mouse turns the desktop cursor control on or off. "
        "A voice command always wins over a gesture."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "mode": {"type": "STRING", "enum": ["hud", "desktop", "inventor", "auto"]},
            "air_mouse": {"type": "STRING", "enum": ["on", "off"]},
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
    if mode:
        try:
            set_mode(mode)
        except ValueError:
            return f"Ne poznajem režim {mode}."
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
    where = "prati prozor u prvom planu" if not r.sticky else "zaključan"
    mouse = ", vazdušni miš uključen" if r.air_mouse else ""
    return f"Gestovi upravljaju režimom {_NAMES[r.mode]} ({where}){mouse}."

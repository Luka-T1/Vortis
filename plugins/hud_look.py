"""Change how the HUD looks by voice: backdrop, motion, glow, scanlines, boot animation."""

PLUGIN = {
    "name": "hud_look",
    "description": (
        "Change the look of the Vortis HUD, live. Use when the user asks for a different HUD "
        "background or style, e.g. 'pozadina zvezde', 'stavi šestouglove', 'heks pozadina', "
        "'obična pozadina', 'smiri animacije', 'ugasi sjaj', 'uključi linije skeniranja', "
        "'kakav je izgled HUD-a'. backdrop: grid (hexagons), stars, plain. "
        "Not for the camera backdrop (that is camera_backdrop) and not for Windows wallpaper."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "backdrop": {"type": "STRING", "enum": ["grid", "stars", "plain"],
                         "description": "grid = hexagons, stars = star field, plain = none"},
            "motion": {"type": "STRING", "enum": ["full", "calm", "off"],
                       "description": "How much the HUD moves"},
            "glow": {"type": "BOOLEAN", "description": "Glow on or off"},
            "scanlines": {"type": "BOOLEAN", "description": "Scanlines on or off"},
            "boot_animation": {"type": "BOOLEAN", "description": "Boot animation on or off"},
        },
        "required": [],
    },
}

KEYS = ("backdrop", "motion", "glow", "scanlines", "boot_animation")
BACKDROP_WORDS = {"grid": "šestouglovi", "stars": "zvezde", "plain": "obična"}
MOTION_WORDS = {"full": "puno", "calm": "smireno", "off": "bez pokreta"}


def _onoff(value: bool) -> str:
    return "uključen" if value else "isključen"


def describe(look: dict) -> str:
    return (f"Pozadina: {BACKDROP_WORDS.get(look.get('backdrop'), look.get('backdrop'))}, "
            f"pokret: {MOTION_WORDS.get(look.get('motion'), look.get('motion'))}, "
            f"sjaj {_onoff(look.get('glow'))}, linije skeniranja {_onoff(look.get('scanlines'))}, "
            f"animacija pokretanja {_onoff(look.get('boot_animation'))}.")


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    wanted = {k: params[k] for k in KEYS if params.get(k) is not None}
    try:
        if not wanted:
            from memory.config_manager import get_ui_look
            return "Trenutni izgled, ser. " + describe(get_ui_look())
        from gui.web_hud import set_ui_look
        look = set_ui_look(**wanted)
    except Exception as e:
        return f"Izgled HUD-a nije promenjen, ser: {e}"
    missed = [k for k, v in wanted.items() if look.get(k) != v]
    if missed:
        return "Neke vrednosti nisu prihvaćene (" + ", ".join(missed) + "). " + describe(look)
    return "Gotovo, ser. " + describe(look)

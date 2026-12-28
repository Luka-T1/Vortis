"""The HUD on the TV and on the phone, by voice."""
PLUGIN = {
    "name": "tv",
    "description": (
        "Show what is on the Vortis screen on the user's TV or phone. Use action show for 'put this on the TV', "
        "'show it on the TV', 'stavi ovo na TV'; the TV shows the same HUD live, so whatever is open here "
        "appears there. Use off for 'take it off the TV', 'skini sa TV-a'. Use connect for 'connect the TV', "
        "'poveži TV', the first time or when the TV has a new address (address only if the user says one). "
        "Use status for whether the TV is connected. Use phone for 'show the HUD on my phone': it opens the "
        "link and the QR code on this screen."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["show", "off", "connect", "status", "phone"]},
            "address": {"type": "STRING", "description": "The TV's IP address, only if the user said it"},
        },
        "required": ["action"],
    },
}


def _status() -> str:
    from core import devices, tv
    from core.hud_mirror import mirror

    name, known = tv.status()
    if not known:
        return "The TV is not connected yet. Say 'connect the TV'."
    if mirror().viewing(name):
        return "The TV is showing the HUD."
    probe = devices.TvProbe()
    probe.host = tv.target()
    probe._check(probe.host)
    return "The TV is on and connected." if probe.online else f"The TV at {name} does not answer; it is probably off."


def _phone(player) -> str:
    win = getattr(player, "_win", None)
    if win is None:
        return "There is no screen to show the phone link on."
    win._web_action_sig.emit({"type": "phone_open"})
    return "The phone link is on the screen."


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import tv

    p = parameters or {}
    action = str(p.get("action") or "show").lower()
    jobs = {"show": tv.show_hud, "off": tv.leave, "status": _status, "phone": lambda: _phone(player),
            "connect": lambda: tv.connect(str(p.get("address") or ""))}
    if action not in jobs:
        return "Unknown action. Use show, off, connect, status or phone."
    return tv.soon(jobs[action], player, action)

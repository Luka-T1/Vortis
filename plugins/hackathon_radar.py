PLUGIN = {
    "name": "hackathon_radar",
    "description": (
        "Find open hackathons that fit the user's AID project (multi-agent AI app that builds software) "
        "and rank them. Use for 'koji hakaton odgovara AID-u', 'ima li novih hakatona', 'skeniraj "
        "hakatone'. refresh=true scans Devpost and Devfolio now; otherwise the last daily scan is used. "
        "The scan also runs every morning at 07:00 by itself. Results show on the HUD; read back the "
        "top ones with deadline, score and why they fit."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "refresh": {"type": "BOOLEAN", "description": "scan the sources now"},
            "limit": {"type": "INTEGER", "description": "how many to read back, default 3"},
        },
        "required": [],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import hackathons

    limit = max(1, min(8, int(parameters.get("limit") or 3)))
    if parameters.get("refresh") or hackathons.stale(20):
        if player is not None:
            player.write_log("SYS: Skeniram hakatone za AID.")
        try:
            hackathons.scan()
        except Exception as e:
            return f"Izvori hakatona se ne javljaju: {e}"
    items = hackathons.latest(max(limit, 5))
    try:
        hackathons.show_card(items)
    except Exception:
        pass
    return hackathons.describe(items, limit)

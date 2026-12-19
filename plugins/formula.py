PLUGIN = {
    "name": "formula",
    "description": (
        "Formula Student suspension and steering engineering: suspension kinematics in 3D (camber gain, toe, bump "
        "steer, roll centre, scrub, caster, kingpin, motion ratio), steering and Ackermann, tires, understeer, step "
        "steer, slalom, lap simulation (acceleration, skidpad, autocross, endurance), setup comparison, test log "
        "reports and a library of standard problems with a recommended fix. For spoken requests use action=command "
        "and pass the user's own words in text, for example 'simuliraj skidpad sa Ackermannom 60 posto', 'pokaži "
        "bump steer za ovaj setup', 'uporedi setup A i B', 'povećaj caster na 6 stepeni', 'proveri setup', "
        "'pokreni wizard za opruge', 'izračunaj amortizere', 'setup sheet', 'design izveštaj', 'napravi prednji uspravnik' (builds the upright in Inventor), 'uvezi tačke iz Inventora' or 'uvezi tačke' from the CSV (only proposes them, the user then says 'primeni predlog'; never say it for the user), 'popis delova', 'uvezi gume', 'objasni mi', "
        "'izvezi'. While a wizard is running pass every answer unchanged, also a bare number, 'dalje', 'nazad', "
        "'preskoči' and 'prekini wizard'. More examples: 'primeni predlog', 'vrati izmenu', 'sačuvaj setup kao A'. action=log compares one or two CSV logs "
        "(MoTeC or AiM exports). The result is shown on the HUD; with the 3D view open a closed fist rotates it "
        "and two hands zoom. Read the returned sentence to the user without changing its numbers."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "command | log"},
            "text": {"type": "STRING", "description": "For command: the user's own words"},
            "path": {"type": "STRING", "description": "For log: path of the CSV log"},
            "other": {"type": "STRING", "description": "For log: path of a second log to compare with"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core.formula.desk import desk

    action = str(parameters.get("action") or "command").strip().lower()
    if action == "command":
        return desk().command(str(parameters.get("text") or ""))
    if action == "log":
        path = str(parameters.get("path") or "").strip()
        if not path.lower().endswith((".csv", ".txt")):
            return "Treba mi putanja CSV loga."
        return desk().do({"op": "log", "path": path, "other": str(parameters.get("other") or "").strip() or None})
    return "action must be command or log."

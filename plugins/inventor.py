PLUGIN = {
    "name": "inventor",
    "description": (
        "Model a part in Autodesk Inventor by voice, without touching Inventor. Lengths are millimetres "
        "(or the name of a parameter). One call is one step and one undo step; it answers with a check "
        "read back from the model (size, volume, mass, feature count), so say that result to the user. "
        "For an F1 part call f1_check with part (what the part is) once: it checks the part against the FIA technical "
        "regulations now and after every later change, also one made by hand. Always say what it reports as not "
        "checked, and never call the part legal. An upright also needs rim_offset. "
        "Actions: new_part; extrude (shape rectangle|circle|polygon|slot on plane xy|xz|yz or on the "
        "top/bottom of the body, operation join|cut|new_body, distance or 'through'); hole (diameter, "
        "x, y, depth or through, from the top; for a threaded hole give thread M4, M5, M6, M8, M10 or M12 instead "
        "of diameter, with optional pitch coarse|fine and thread_depth); revolve (diameter, inner_diameter, height, angle); "
        "fillet / chamfer (edges all|top|bottom|vertical|outer); shell (thickness, open top|bottom|none); "
        "pattern (kind circular|rectangular, count, spacing, axis); parameter (name, value); parameters; "
        "suggest (list design improvements the copilot found); accept (do the suggestion, id or number); "
        "skip; resize (axis x|y|z, value mm); mirror (last feature across plane yz|xz|xy); lighten (Jarvis lays "
        "out standard lightening holes through the top face); material (al7075|ti64|cfrp|steel4340); mass "
        "(mass, volume, centre of mass); from_image (Jarvis reads a photo or drawing of a part, estimates "
        "its sizes and models it: block, channel, counterbored holes, engraved text; path of the picture "
        "or the newest one, and length/width/height in mm when the user gives a real measurement, which "
        "rescales the rest; say the estimated sizes back and ask for one real measurement); image (path "
        "of a photo or sketch placed as a reference on the top plane, width mm); fillet, chamfer and shell propose their own size when none is given; undo; redo; view (iso|front|top|right|left|back|bottom|fit); look (where turn_left|turn_right|turn_up|turn_down|slide_left|slide_right|slide_up|slide_down|closer|farther: only the picture moves, 'okreni model levo', 'približi'); status; save (path); export "
        "(format stl|step|pdf); drawing (2D technical drawing of the part on A3 with views and dimensions, "
        "saved as PDF; use this for 'tehnički crtež' or 'crtež sa kotama', and read out what it says is not "
        "dimensioned); version_save (keep the part as it is now as a version, optional name), versions (list them), "
        "version_compare (what changed from version to with_version, or to the part as it is now), version_restore "
        "(put a version in place of the open part; only when the user clearly asks to go back to a version, "
        "never for a plain undo; the current state is kept as a version first, so say its number). "
        "Example 'rupa sa navojem M6 dubine 12' -> hole thread M6 depth 12. Example 'kutija 60 puta 40 visine 20' -> extrude shape rectangle width 60 "
        "depth 40 distance 20. Break a bigger request into several calls in order."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": [
                "new_part", "f1_check", "extrude", "hole", "revolve", "fillet", "chamfer", "shell", "pattern",
                "version_save", "versions", "version_compare", "version_restore",
                "parameter", "parameters", "suggest", "accept", "skip", "resize", "undo", "redo", "view", "status",
                "save", "export", "mirror", "lighten", "material", "mass", "image", "from_image",
                "drawing", "look"]},
            "where": {"type": "STRING", "description": "for look", "enum": [
                "turn_left", "turn_right", "turn_up", "turn_down", "slide_left", "slide_right", "slide_up", "slide_down",
                "closer", "farther"]},
            "material": {"type": "STRING", "enum": ["al7075", "ti64", "cfrp", "steel4340"]},
            "id": {"type": "STRING", "description": "suggestion id or its number"},
            "shape": {"type": "STRING", "enum": ["rectangle", "circle", "polygon", "slot"]},
            "plane": {"type": "STRING", "description": "xy, xz, yz, top, bottom, front, back, left, right"},
            "on": {"type": "STRING", "description": "top or bottom: sketch on that side of the body"},
            "offset": {"type": "STRING", "description": "plane offset, mm"},
            "operation": {"type": "STRING", "enum": ["join", "cut", "new_body", "intersect"]},
            "direction": {"type": "STRING", "enum": ["positive", "negative", "symmetric"]},
            "width": {"type": "STRING"},
            "depth": {"type": "STRING"},
            "length": {"type": "STRING"},
            "diameter": {"type": "STRING"},
            "inner_diameter": {"type": "STRING"},
            "height": {"type": "STRING"},
            "distance": {"type": "STRING", "description": "mm, a parameter name, or 'through'"},
            "thread": {"type": "STRING", "description": "metric thread of a hole: M4, M5, M6, M8, M10, M12"},
            "pitch": {"type": "STRING", "description": "coarse, fine or mm; coarse when not said"},
            "thread_depth": {"type": "STRING", "description": "mm, when shorter than the hole"},
            "sides": {"type": "INTEGER"},
            "x": {"type": "STRING", "description": "centre x, mm"},
            "y": {"type": "STRING", "description": "centre y, mm"},
            "radius": {"type": "STRING"},
            "thickness": {"type": "STRING"},
            "edges": {"type": "STRING", "enum": ["all", "top", "bottom", "vertical", "outer"]},
            "open": {"type": "STRING", "enum": ["top", "bottom", "none"]},
            "kind": {"type": "STRING", "enum": ["circular", "rectangular"]},
            "count": {"type": "INTEGER"},
            "spacing": {"type": "STRING"},
            "axis": {"type": "STRING", "enum": ["x", "y"]},
            "angle": {"type": "STRING", "description": "degrees"},
            "name": {"type": "STRING"},
            "value": {"type": "STRING"},
            "view": {"type": "STRING", "enum": ["iso", "front", "back", "top", "bottom", "right", "left", "fit"]},
            "format": {"type": "STRING", "enum": ["stl", "step", "pdf"]},
            "path": {"type": "STRING"},
            "version": {"type": "STRING", "description": "version number, its name, or last"},
            "with_version": {"type": "STRING", "description": "for version_compare: the second version; "
                                                              "current when not said"},
            "part": {"type": "STRING", "description": "for f1_check; none stops the checks", "enum": [
                "front_upright", "rear_upright", "front_brake_disc", "rear_brake_disc", "brake_caliper",
                "front_suspension_fairing", "rear_suspension_fairing", "none"]},
            "rim_offset": {"type": "STRING", "description": "for f1_check of an upright: mm from the wheel centre "
                                                            "inboard to the inner plane of the wheel rim"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core.inventor.service import service

    params = dict(parameters or {})
    action = str(params.pop("action", "") or "").strip().lower()
    if not action:
        return "Say what to do in Inventor."
    if player is not None:
        player.write_log(f"SYS: Inventor · {action}")
    try:
        from core.gesture_modes import set_mode

        set_mode("inventor", sticky=False)
    except Exception:
        pass
    try:
        from core.copilot import copilot

        speak = getattr(player, "request_say", None) if player else None
        if speak:
            copilot().speaker = speak
    except Exception:
        pass
    if action == "look":
        return service().look(params.get("where"))
    return service().run(action, params)

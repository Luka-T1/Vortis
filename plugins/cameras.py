PLUGIN = {
    "name": "cameras",
    "description": (
        "The computer's cameras, by name. action list for 'which cameras do I have', "
        "'what camera are you using'; use with camera = the name or number the user said for "
        "'use the OBS camera', 'switch to camera 2', 'use my USB webcam' (every camera feature - "
        "the camera backdrop, gestures, face lock, looking at the user - then uses it); auto for "
        "'pick the camera automatically' (the first camera). Only switches the device; it never "
        "turns the camera on by itself and never records."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["list", "use", "auto"]},
            "camera": {"type": "STRING", "description": "For use: the camera's name or number as said"},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        from core import cameras, webcam

        p = parameters or {}
        action = str(p.get("action") or "list").lower()
        cams = cameras.list_cameras(refresh=action != "list")
        if action == "list":
            if not cams:
                return "No camera was found on this computer."
            now = cameras.chosen(cams)
            rows = [f"{c['index'] + 1}. {c['name']}" + (" (in use)" if c["index"] == now else "")
                    for c in cams]
            return "Cameras: " + "; ".join(rows) + ("" if now is not None else ". Choice: automatic (the first).")
        if action == "auto":
            cameras.save_choice(None)
            webcam.reopen()
            return "Camera choice is automatic again: the first camera."
        if action == "use":
            asked = str(p.get("camera") or "").strip()
            if not asked:
                return "Which camera? Names: " + ", ".join(c["name"] for c in cams)
            cam = cameras.find(asked, cams)
            if cam is None:
                names = ", ".join(c["name"] for c in cams) or "none"
                return f"No camera matches '{asked}'. The cameras here are: {names}. Nothing was changed."
            cameras.save_choice(cam["index"], cam["name"])
            webcam.reopen()
            return f"Now using {cam['name']} for every camera feature."
        return f"Unknown action {action}."
    except Exception as e:  # plugins never raise
        return f"The cameras could not be read: {type(e).__name__}: {e}"

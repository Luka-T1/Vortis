PLUGIN = {
    "name": "sensors",
    "description": (
        "What is using the camera or watching the screen right now, and the switch that stops it. "
        "Use action stop_all for 'stop all', 'stop everything', 'turn off the camera, the screen sharing "
        "and the mic', 'privacy stop' (stops every camera and screen feature and mutes the microphone). "
        "stop_camera for 'turn off the camera' or 'stop using the webcam' (camera features only), "
        "stop_screen for 'stop watching my screen' or 'stop sharing the screen' (screen features only), "
        "list for 'what is watching me', 'is the camera on'."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["stop_all", "stop_camera", "stop_screen", "list"]},
        },
        "required": ["action"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        from core import sensors

        action = str((parameters or {}).get("action") or "list").lower()
        if action == "list":
            return sensors.describe()
        if action == "stop_camera":
            keys = sensors.stop_kind("camera")
            out = f"Camera stopped ({', '.join(keys)})." if keys else "Nothing was using the camera."
        elif action == "stop_screen":
            keys = sensors.stop_kind("screen")
            out = f"Screen watching stopped ({', '.join(keys)})." if keys else "Nothing was watching the screen."
        elif action == "stop_all":
            keys = sensors.stop_all()
            out = ("Stopped " + ", ".join(keys) + " and muted the microphone.") if keys \
                else "Nothing was watching; the microphone is muted."
        else:
            return f"Unknown action {action}."
        try:
            from core.hud_state import STATE

            STATE.toast(out.upper()[:60])
        except Exception:
            pass
        return out
    except Exception as e:
        return f"Could not stop the sensors: {e}"

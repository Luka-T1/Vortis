"""Modelling with the hands: a 3D desk on the HUD, bodies by voice, the result to Inventor."""
from __future__ import annotations

import threading

PLUGIN = {
    "name": "clay",
    "description": (
        "The 3D modelling desk on Jarvis's own screen, where the user shapes bodies with the hands like clay. "
        "Use it whenever the user wants to model or shape something by hand or asks for a display to model on: "
        "'give me the display', 'modelujemo deo', 'hajde da modelujemo', 'let's model a part', 'open the 3D tab', "
        "'napravi mi display da modelujem rukama' -> action open, at once and without questions. Never look at the "
        "screen, open Inventor or use operate for that. While the desk is open every request about a shape goes here, "
        "not to the inventor tool: 'napravi mi kocku' / 'make a cube' -> add kind box (it opens the desk by itself). "
        "The user then pulls, moves, turns and scales it with the hands. "
        "Actions: open; close (the bodies are kept); add (kind box|cylinder|cone|sphere, sizes in mm, on = name of the "
        "body it stands on, cut=true for a hole or a pocket: 'izbuši rupu 10' -> add cylinder cut diameter 10); "
        "size (target, width|depth|height|diameter in mm, or scale 2 for twice as big); move (dx, dy, dz in mm; "
        "z is up; on = put it on top of that body, center=true puts it in the middle of it); turn (axis x|y|z, "
        "angle in degrees); role (role cut|solid); copy; delete; clear; undo; redo; tool (tool pull|move|lift|turn: "
        "what one pinched hand does); snap (step in mm); status; to_inventor ('pokaži mi ovo u Inventoru', "
        "'prebaci u Inventor', 'show me this in Inventor': builds it as a real part with these sizes). "
        "target is a name such as 'Box 1', a kind such as 'kocka', or empty for the selected body. "
        "Inventor is often heard as 'inventar'. The result is always on the screen, so answer in a few words."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["open", "close", "add", "size", "move", "turn", "role", "copy",
                                                  "delete", "clear", "undo", "redo", "tool", "snap", "status",
                                                  "to_inventor"]},
            "kind": {"type": "STRING", "enum": ["box", "cylinder", "cone", "sphere"]},
            "target": {"type": "STRING", "description": "Body to change; empty for the selected one"},
            "on": {"type": "STRING", "description": "Body to stand on, or to cut when cut is true"},
            "cut": {"type": "BOOLEAN", "description": "For add: the body is taken away from the others"},
            "center": {"type": "BOOLEAN", "description": "For move with on: into the middle, not on top"},
            "width": {"type": "STRING", "description": "mm, along x"},
            "depth": {"type": "STRING", "description": "mm, along y"},
            "height": {"type": "STRING", "description": "mm, along z"},
            "diameter": {"type": "STRING", "description": "mm"},
            "scale": {"type": "STRING", "description": "For size: factor, 2 is twice as big, 0.5 is half"},
            "x": {"type": "STRING", "description": "For add: centre in mm"},
            "y": {"type": "STRING", "description": "For add: centre in mm"},
            "z": {"type": "STRING", "description": "For add: centre in mm"},
            "dx": {"type": "STRING"},
            "dy": {"type": "STRING"},
            "dz": {"type": "STRING", "description": "mm, up is positive"},
            "axis": {"type": "STRING", "enum": ["x", "y", "z"]},
            "angle": {"type": "STRING", "description": "degrees"},
            "role": {"type": "STRING", "enum": ["solid", "cut"]},
            "tool": {"type": "STRING", "enum": ["pull", "move", "lift", "turn"]},
            "step": {"type": "STRING", "description": "For snap: 0.5, 1, 5 or 10 mm"},
            "name": {"type": "STRING", "description": "For to_inventor: name of the part"},
        },
        "required": ["action"],
    },
}

WAIT = 8.0      # seconds a transfer may hold the conversation before it goes on in the background


def _transfer(name: str, player) -> str:
    from core import clay

    done: list = []
    late = False
    lock = threading.Lock()
    ready = threading.Event()

    def work() -> None:
        text = clay.to_inventor(name)
        with lock:
            done.append(text)
            tell = late
        ready.set()
        speak = getattr(player, "request_say", None) if player else None
        if tell and speak:
            try:
                speak(f"In one short sentence tell the user the result of the transfer to Inventor: {done[0]}")
            except Exception as e:
                print(f"[Clay] {e}")

    threading.Thread(target=work, daemon=True, name="clay-inventor").start()
    ready.wait(WAIT)
    with lock:
        if done:
            return done[0]
        late = True
    return "Inventor is building it; you will be told when it is ready. Say only that it is on its way."


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import clay

    p = {k: v for k, v in (parameters or {}).items() if v not in (None, "")}
    action = str(p.get("action") or "open").lower()
    target = str(p.get("target") or "")
    size = {k: p.get(k) for k in ("width", "depth", "height", "diameter")}
    try:
        if action == "close":
            return "Closed; the bodies are kept." if clay.desk().hide() else "The modelling desk is not open."
        if action == "to_inventor":
            return _transfer(str(p.get("name") or ""), player)
        if action == "status":
            return clay.desk().summary()
        d = clay.open_desk() if not clay.is_open() else clay.desk()
        if action == "open":
            return "The modelling desk is on the screen. " + d.summary()
        if action == "add":
            made = d.add(str(p.get("kind") or "box"), "cut" if p.get("cut") is True or p.get("role") == "cut" else "solid",
                         size, {k: p.get(k) for k in "xyz"}, str(p["on"]) if p.get("on") else None)
            return f"Done: {clay.describe(made)}."
        if action == "size":
            return f"Done: {clay.describe(d.resize(target, size, p.get('scale')))}."
        if action == "move":
            made = d.move(target, {k: p.get("d" + k) for k in "xyz"}, str(p["on"]) if p.get("on") else None,
                          p.get("center") is True)
            return f"Done: {made['name']} moved."
        if action == "turn":
            made = d.turn(target, str(p.get("axis") or "z"), p.get("angle", 90))
            return f"Done: {made['name']} turned."
        if action == "role":
            made = d.role(target, str(p.get("role") or "cut"))
            return f"Done: {made['name']} is {'a cut' if made['role'] == 'cut' else 'solid'}."
        if action == "copy":
            return f"Done: {clay.describe(d.duplicate(target))}."
        if action == "delete":
            return f"Done: {d.delete(target)['name']} is gone."
        if action == "clear":
            return "Done: the desk is empty." if d.clear() else "The desk is already empty."
        if action in ("undo", "redo"):
            return "Done." if getattr(d, action)() else f"Nothing to {action}."
        if action == "tool":
            d.set_tool(str(p.get("tool") or ""))
            return f"Done: a pinched hand will {d.tool}."
        if action == "snap":
            return f"Done: steps of {d.set_snap(p.get('step', 1)):g} mm."
    except clay.ClayError as e:
        return f"Not done: {e}."
    return f"Unknown action {action}."

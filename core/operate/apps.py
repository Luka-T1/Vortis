from __future__ import annotations

import subprocess
import sys

ALLOWED = {
    "inventor": None,
    "excel": "excel",
    "word": "winword",
    "powerpoint": "powerpnt",
    "notepad": "notepad",
    "calculator": "calc",
    "explorer": "explorer",
    "vscode": "code",
    "terminal": "wt",
    "paint": "mspaint",
}
ALIASES = {"autodesk inventor": "inventor", "file explorer": "explorer", "files": "explorer",
           "calc": "calculator", "vs code": "vscode", "code": "vscode", "visual studio code": "vscode",
           "windows terminal": "terminal", "ms paint": "paint", "winword": "word", "powerpnt": "powerpoint"}
BLOCKED_WORDS = (
    "instagram", "facebook", "tiktok", "twitter", "snapchat", "reddit", "whatsapp", "telegram",
    "discord", "messenger", "linkedin", "pinterest", "youtube", "twitch", "gmail", "outlook",
    "mail", "x.com",
)


def blocked(text: str) -> bool:
    low = str(text).lower()
    return any(w in low for w in BLOCKED_WORDS)


def normalize(name: str) -> str:
    low = str(name or "").strip().lower()
    return ALIASES.get(low, low)


def launch(args: dict) -> str:
    raw = str(args.get("name") or "")
    if blocked(raw):
        return "That app is not opened automatically. Ask the user to open it."
    name = normalize(raw)
    if name not in ALLOWED:
        return f"{raw or 'That'} is not on the allowed list: {', '.join(sorted(ALLOWED))}."
    if name == "inventor":
        from core.inventor.service import service

        return service().ensure_running()
    if sys.platform != "win32":
        return "Launching apps is supported on Windows only."
    subprocess.Popen(["cmd", "/c", "start", "", ALLOWED[name]], creationflags=0x08000000)
    return f"Started {name}."


def inventor(args: dict) -> str:
    from core.inventor.service import service

    action = str(args.get("action") or "").strip().lower()
    if not action:
        return "Give an action."
    params = args.get("params")
    if not isinstance(params, dict):
        params = {k: v for k, v in args.items() if k not in ("action", "params")}
    return service().run(action, params)


DECLARATIONS = [
    {
        "name": "launch_app",
        "description": (
            "Start a work application on the user's PC. Allowed: " + ", ".join(sorted(ALLOWED))
            + ". Social media, messengers and mail are never opened this way."),
        "input_schema": {"type": "object", "properties": {"name": {"type": "string"}},
                         "required": ["name"]},
    },
    {
        "name": "inventor",
        "description": (
            "Model in Autodesk Inventor, one step per call, each read back from the model. "
            "Lengths in millimetres. Actions: new_part; extrude (shape rectangle|circle|polygon|slot, "
            "width, depth, diameter, plane xy|xz|yz, on top|bottom, operation join|cut, distance or "
            "'through'); hole (diameter, x, y, depth); revolve; fillet and chamfer (edges "
            "all|top|bottom|vertical|outer, radius or distance); shell (thickness, open top|bottom|none); "
            "pattern (kind, count, spacing, axis); resize (axis x|y|z, value); parameter (name, value); "
            "suggest; accept; view; status; save; export (format stl|step). Build a whole part by "
            "calling it step after step, checking size and feature count each time, then call suggest "
            "and apply improvements that clearly help."),
        "input_schema": {"type": "object", "properties": {
            "action": {"type": "string"},
            "params": {"type": "object", "description": "Arguments of the action"},
        }, "required": ["action"]},
    },
]

HANDLERS = {"launch_app": launch, "inventor": inventor}

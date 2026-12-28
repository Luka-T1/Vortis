"""Write code by voice into VS Code and watch it on the TV."""

PLUGIN = {
    "name": "code_on_tv",
    "description": (
        "Writes the code the user dictates into the file open in VS Code and shows it on the TV. Use for "
        "'napiši mi tu funkciju', 'ispiši mi kod na TV-u', 'hoću da izgleda ovako', 'promeni ovo dugme', "
        "'prebaci ekran na TV', 'prikaži VS Code na TV-u', 'write this in VS Code'. "
        "action=write changes one file: put everything the user asked for in instruction; leave file and "
        "project empty to use the file in front in VS Code. action=show puts VS Code on the TV; "
        "view=screen shows the whole screen, only when the user asks for the whole screen. "
        "action=stop ends the picture. To take a change back use undo. Not for changes across many "
        "files or for running tests (dev_assist) and not for the HUD on the TV."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["write", "show", "stop"]},
            "instruction": {"type": "STRING",
                            "description": "For write: the whole request, with every detail of how the code should look"},
            "file": {"type": "STRING", "description": "File name or path; empty for the file in front in VS Code"},
            "project": {"type": "STRING", "description": "Project folder name; empty for the one open in VS Code"},
            "language": {"type": "STRING", "description": "For a new file without an extension"},
            "view": {"type": "STRING", "enum": ["editor", "screen"]},
        },
        "required": ["action"],
    },
}


def _show(view: str) -> str:
    from core import code_tv, tv

    code_tv.show(view)
    on_tv, said = tv.show_code()
    if on_tv:
        if view != "screen":
            code_tv.focus_editor()
        return said
    return (f"The TV did not open the page by itself. {said} Tell the user briefly that they can also press "
            "Windows and K on the computer and pick the TV.")


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import code_tv

    p = parameters or {}
    action = str(p.get("action") or "").strip().lower()
    try:
        if action == "show":
            from core import tv

            view = "screen" if str(p.get("view") or "").strip().lower() == "screen" else "editor"
            return tv.soon(lambda: _show(view), player, "code")
        if action == "stop":
            code_tv.CAMERA.stop()
            return "The picture on the TV is off."
        if action != "write":
            return "action must be write, show or stop."
        instruction = str(p.get("instruction") or "").strip()
        if not instruction:
            return "What should the code do?"
        folder, path = code_tv.resolve(str(p.get("file") or ""), str(p.get("project") or ""),
                                       str(p.get("language") or ""))
        new = not path.exists()
        if not code_tv.start_write(folder, path, instruction, player):
            return "I am still writing the previous change. Ask again when it is done."
        return (f"Writing {'the new file ' if new else 'in '}{path.name} in {folder.name}; the result will be "
                "announced. Say only a few words now.")
    except code_tv.CodeError as e:
        return str(e)
    except Exception as e:
        return f"The code could not be put on the TV: {e}"

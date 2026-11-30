import threading

PLUGIN = {
    "name": "project_code",
    "description": (
        "Works with the code of one of the user's own projects on this PC (for example the neural "
        "console app): action=open finds the project by name or path and opens it in VS Code; "
        "action=explain reads the code and explains what it does and how it works, shown on the "
        "screen (pass a question to focus it); action=params lists the settings that can be tuned "
        "(constants, command line defaults, numbers in config files); action=set changes one of them "
        "(name or number from params, and the value), keeping a backup, and can be undone; "
        "action=recent lists recent projects. The project is remembered, so later calls can omit it."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "open | explain | params | set | recent"},
            "project": {"type": "STRING", "description": "Project folder name or full path; empty for the last one"},
            "question": {"type": "STRING", "description": "For explain: what to focus on"},
            "name": {"type": "STRING", "description": "For set: parameter name or its number from params"},
            "value": {"type": "STRING", "description": "For set: the new value"},
            "filter": {"type": "STRING", "description": "For params: only names containing this"},
        },
        "required": ["action"],
    },
}


def _explain(folder, question: str, player) -> None:
    from core import gemini, projects, specialists

    ctx = projects.context(folder, question)
    ask = question or "What does this project do, how is it structured, how do I run it, and which parameters matter most?"
    text = gemini.text(
        "You are a senior engineer explaining a codebase to its owner. Use the context below. Start with "
        "a two sentence summary meant to be spoken, then a line with ---, then markdown with sections: "
        "What it does, How it runs, Key files, Parameters worth tuning (name, effect, sensible range). "
        f"Answer this: {ask}\n\nCONTEXT:\n{ctx}", tier=gemini.SMART, timeout_ms=90_000)
    if not text:
        specialists.say(player, "I could not get an explanation from the model right now. Tell the user briefly.")
        return
    specialists.present(player, f"Code · {folder.name}", ask, text)


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import projects

    action = str(parameters.get("action") or "").strip().lower()
    if action == "recent":
        items = projects.recent()
        return "Recent projects: " + "; ".join(items) if items else "No project has been opened yet."
    try:
        folder = projects.find(str(parameters.get("project") or ""))
    except FileNotFoundError as e:
        return f"{e}. Say the folder name or the full path."
    projects.remember(folder)
    if action == "open":
        ov = projects.overview(folder)
        how = projects.open_in_editor(folder)
        entry = ", ".join(ov["entry"][:3]) or "no obvious entry file"
        return (f"Opened {folder.name} in {how or 'nothing; opening failed'}. {ov['files']} files; "
                f"entry: {entry}.")
    if action == "explain":
        threading.Thread(target=_explain, args=(folder, str(parameters.get("question") or ""), player),
                         daemon=True, name="project-explain").start()
        return f"Reading {folder.name}; the explanation will be on the screen in a moment. Tell the user briefly."
    if action == "params":
        found = projects.params(folder)
        flt = str(parameters.get("filter") or "").strip().lower()
        if flt:
            found = [p for p in found if flt in p.name.lower() or flt in p.file.lower()]
        if not found:
            return "I found no tunable parameters there."
        if player:
            try:
                player.show_content(f"Parameters · {folder.name}",
                                    "\n".join(f"- {p.label()}" for p in found[:120]))
            except Exception:
                pass
        return (f"{len(found)} parameters are on the screen. The first ones: "
                + "; ".join(f"{p.n}. {p.name} = {p.value!r}" for p in found[:6]) + ".")
    if action == "set":
        found = projects.params(folder)
        try:
            prm = projects.pick(found, str(parameters.get("name") or ""))
            new, saved = projects.set_param(folder, prm, parameters.get("value"))
        except (KeyError, ValueError, SyntaxError, OSError) as e:
            return f"Not changed: {e}"
        return (f"{prm.name} in {prm.file} line {prm.line} is now {new!r} (was {prm.value!r}). "
                f"Backup saved; say undo to revert.")
    return "action must be open, explain, params, set or recent."

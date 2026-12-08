from pathlib import Path

from core import lifecycle

WORKPLACE = Path.home() / "workplace"

PLUGIN = {
    "name": "dev_assist",
    "description": (
        "Developer assistant for the user's own projects in the workplace folder: "
        "explain or review code, find where something is done, run the tests or build, fix a bug, "
        "add a feature, check git status. Works through the Operator inside that project folder; "
        "changes and commands that alter anything wait for the user's confirmation on screen. "
        "Returns at once and works in the background."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "task": {"type": "STRING", "description": "The full developer task, with every detail"},
            "project": {"type": "STRING", "description": "Project folder name; may be left out when the workplace folder holds a single project"},
            "deep": {"type": "BOOLEAN", "description": "True for hard design or debugging work"},
        },
        "required": ["task"],
    },
}


def projects(root: Path = WORKPLACE) -> list:
    try:
        return sorted(p for p in root.iterdir() if p.is_dir() and not p.name.startswith("."))
    except Exception:
        return []


def resolve(name: str, root: Path = WORKPLACE):
    found = projects(root)
    if not (name or "").strip():
        return found[0] if len(found) == 1 else None
    want = "".join(ch for ch in name.lower() if ch.isalnum())
    for p in found:
        if "".join(ch for ch in p.name.lower() if ch.isalnum()) == want:
            return p
    starts = [p for p in found if p.name.lower().replace("-", "").startswith(want)]
    return starts[0] if len(starts) == 1 else None


def brief(task: str, folder: Path) -> str:
    return (
        f"Developer task in the project {folder.name}, folder {folder}.\n"
        f"Task: {task}\n\n"
        "How to work: first read AGENTS.md, CLAUDE.md or README.md in that folder if they exist, "
        "then run `git status --short` and `git log -5 --oneline` with cwd set to the folder. Pass "
        "that folder as cwd to every command and stay inside it. Find the relevant code with "
        "find_files and read_file before changing anything. After a change run the project's own "
        "tests, type check or build and report the real output. Do not commit, push, delete "
        "branches or install packages unless the task asks for it. Never show the contents of "
        ".env files, keys or tokens. In the details give the files you changed, the test result "
        "and the next step.")


def run(parameters: dict, player=None, session_memory=None) -> str:
    task = str(parameters.get("task") or "").strip()
    if not task:
        return "I need the developer task first."
    folder = resolve(str(parameters.get("project") or ""))
    if folder is None:
        names = ", ".join(p.name for p in projects()) or "none"
        return f"No such project in the workplace folder. Projects there: {names}. Ask which one (or say which project)."
    try:
        from core import first_steps
        from plugins import operate

        first_steps.mark("operator")
        if player:
            try:
                player.write_log(f"SYS: dev assistant on {folder.name}: {task[:100]}")
            except Exception:
                pass
        lifecycle.spawn("Code work", operate._work, brief(task, folder), "", bool(parameters.get("deep")),
                        player=player, name="dev-assist")
        return (f"Started on {folder.name} in the background. Tell the user in a few words that you "
                "are on it; the result will be shown and handed to you to say.")
    except Exception as e:
        return f"The developer assistant could not start: {e}"

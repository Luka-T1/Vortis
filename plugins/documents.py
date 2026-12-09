import sys
from pathlib import Path

from core import lifecycle
from core.user_dirs import folder as _user_folder

OUT = _user_folder("documents") / "Vortis"
REPO = Path(__file__).resolve().parent.parent

PLUGIN = {
    "name": "documents",
    "description": (
        "Create or work on spreadsheets and Word documents: a table of expenses, a budget, a "
        "comparison, a report, a calculation sheet, or reading and fixing an existing .xlsx, "
        ".docx or .csv file. Every number is computed by running Python, never guessed. Saves to "
        "Documents\\Vortis and opens the result. Returns at once and works in the background. Only "
        "for a file the user asked for; to show text, a plan or notes on screen use show_text. "
        "It makes xlsx, docx or csv, never PDF."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "task": {"type": "STRING", "description": "What the document should contain or what to do, with all data the user gave"},
            "file": {"type": "STRING", "description": "Existing file to read or change, if any"},
            "format": {"type": "STRING", "description": "xlsx | docx | csv, empty to choose"},
        },
        "required": ["task"],
    },
}


def python_exe() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        exe = exe.with_name("python.exe")
    return str(exe)


def brief(task: str, file: str = "", fmt: str = "") -> str:
    py = python_exe()
    src = f"Source file: {file}. Read it first with `& '{py}' -m core.doctools inspect '{file}'` (cwd {REPO}).\n" if file else ""
    want = f"Output format: {fmt}.\n" if fmt else ""
    return (
        f"Document task: {task}\n{src}{want}"
        f"Save results in {OUT} with a clear file name; never overwrite the source, write a new "
        "version next to it instead.\n"
        "Never do arithmetic, totals, averages, unit conversions or date differences in your head: "
        f"write a Python script with write_file into {OUT}\\scripts and run it with run_command "
        f"`& '{py}' '<script>'`, and use only the numbers it prints. For tables you may write a JSON "
        f"spec and run `& '{py}' -m core.doctools xlsx <spec.json> <out.xlsx>` with cwd {REPO} "
        "(spec: {\"sheets\": [{\"name\": ..., \"rows\": [[header...], [values...]], \"totals\": true, "
        "\"number_format\": \"#,##0.00\", \"chart\": {\"type\": \"bar|line|pie|scatter\", \"title\": ..., "
        "\"x\": <category column number>, \"y\": [<value column numbers>]}}]}; add a chart whenever the "
        "user asks for a graph or the data is a trend or comparison), or `docx` with {\"title\": ..., \"blocks\": [{\"h\": ...}, "
        "{\"p\": ...}, {\"bullets\": [...]}, {\"table\": [[...]]}]}. In Excel keep totals as formulas so "
        "the sheet stays live. When finished, open the file with open_target and put the key figures "
        "on the screen as a table.")


def run(parameters: dict, player=None, session_memory=None) -> str:
    task = str(parameters.get("task") or "").strip()
    if not task:
        return "I need to know what the document should contain."
    try:
        from core import first_steps
        from plugins import operate

        (OUT / "scripts").mkdir(parents=True, exist_ok=True)
        first_steps.mark("operator")
        text = brief(task, str(parameters.get("file") or "").strip(), str(parameters.get("format") or "").strip())
        lifecycle.spawn("Documents", operate._work, text, "", False, player=player, name="documents")
        return ("Started in the background. Tell the user in a few words that you are on it; the "
                "file will open and the result will be handed to you to say.")
    except Exception as e:
        return f"The document job could not start: {e}"

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

from core import confirm, send_guard
from core.operate import apps, connectors, linked

MAX_OUT = 8000
HOME = Path.home()
from core.user_dirs import folder as _user_folder

ROOTS = [_user_folder("documents"), _user_folder("downloads"), _user_folder("desktop"), HOME / "workplace"]

SAFE_HEAD = {
    "get-childitem", "gci", "ls", "dir", "get-content", "gc", "cat", "type", "select-string",
    "sls", "findstr", "get-item", "test-path", "get-process", "get-date", "where", "get-location",
    "pwd", "measure-object", "get-filehash", "tree", "hostname", "whoami", "get-service",
    "get-itemproperty", "resolve-path", "get-command", "get-volume", "get-disk", "get-ciminstance",
}
SAFE_PIPE = {
    "select-object", "select", "sort-object", "sort", "format-table", "ft", "format-list", "fl",
    "out-string", "measure-object", "measure", "select-string", "sls", "group-object", "group",
    "get-unique", "unique", "convertto-json", "convertto-csv",
}
SAFE_GIT = {"status", "log", "diff", "show", "branch", "remote", "ls-files", "blame", "tag"}
BAD_CHARS = re.compile(r"[;&><`$(){}]")

DECLARATIONS = [
    {
        "name": "find_files",
        "description": (
            "Search the user's computer by name, by words inside documents, by type and by "
            "how recently the file changed. Uses the Windows search index, so it is fast and "
            "covers PDF, Word, text and code content. Returns path, size and date."),
        "input_schema": {"type": "object", "properties": {
            "name": {"type": "string", "description": "Part of the file name"},
            "text": {"type": "string", "description": "Words that appear inside the file"},
            "extension": {"type": "string", "description": "For example pdf, docx, ipt, py"},
            "folder": {"type": "string", "description": "Only below this folder"},
            "days": {"type": "integer", "description": "Only files changed in the last N days"},
            "limit": {"type": "integer", "description": "Maximum results, default 15"},
        }},
    },
    {
        "name": "read_file",
        "description": "Read a text, code, PDF or Word file. Returns the beginning of it.",
        "input_schema": {"type": "object", "properties": {
            "path": {"type": "string"},
            "max_chars": {"type": "integer", "description": "Default 6000"},
        }, "required": ["path"]},
    },
    {
        "name": "list_dir",
        "description": "List a folder with sizes and dates.",
        "input_schema": {"type": "object", "properties": {"path": {"type": "string"}},
                         "required": ["path"]},
    },
    {
        "name": "run_command",
        "description": (
            "Run a PowerShell command. Read-only commands (listing, reading, searching, git "
            "status or log) run at once. Anything that changes things is shown to the user "
            "first and runs only if they confirm. Do not retry a command that is waiting "
            "for confirmation."),
        "input_schema": {"type": "object", "properties": {
            "command": {"type": "string"},
            "cwd": {"type": "string", "description": "Working folder"},
            "reason": {"type": "string", "description": "One short sentence on why"},
        }, "required": ["command"]},
    },
    {
        "name": "write_file",
        "description": (
            "Create a file. A new file inside the user's folders is written at once. "
            "Replacing an existing file needs the user's confirmation."),
        "input_schema": {"type": "object", "properties": {
            "path": {"type": "string"}, "content": {"type": "string"},
        }, "required": ["path", "content"]},
    },
    {
        "name": "open_target",
        "description": "Open a file, folder or web address on the user's screen.",
        "input_schema": {"type": "object", "properties": {"target": {"type": "string"}},
                         "required": ["target"]},
    },
    {
        "name": "recall",
        "description": (
            "Search earlier conversations between the user and the assistant by key words, "
            "optionally limited to the last N days."),
        "input_schema": {"type": "object", "properties": {
            "query": {"type": "string"}, "days": {"type": "integer"},
        }, "required": ["query"]},
    },
    {
        "name": "screen_image",
        "description": (
            "Take a picture of the user's screen and look at it yourself. Use it for charts, "
            "drawings, 3D models, error dialogs, anything the element list cannot describe. "
            "Optionally crop to a region in pixels."),
        "input_schema": {"type": "object", "properties": {
            "x": {"type": "integer"}, "y": {"type": "integer"},
            "width": {"type": "integer"}, "height": {"type": "integer"},
        }},
    },
    {
        "name": "screen_look",
        "description": (
            "Read what is on the user's screen: the active app, window title and the list of "
            "clickable and readable elements with ids. Use before screen_click or screen_type."),
        "input_schema": {"type": "object", "properties": {}},
    },
    {
        "name": "screen_click",
        "description": "Click an element from the last screen_look by its id.",
        "input_schema": {"type": "object", "properties": {"id": {"type": "integer"}},
                         "required": ["id"]},
    },
    {
        "name": "screen_type",
        "description": "Type text into the focused field, or into an element id. Never for passwords.",
        "input_schema": {"type": "object", "properties": {
            "text": {"type": "string"}, "id": {"type": "integer"},
        }, "required": ["text"]},
    },
    {
        "name": "screen_key",
        "description": "Press a key or a combination such as enter, ctrl+s, alt+tab.",
        "input_schema": {"type": "object", "properties": {"keys": {"type": "string"}},
                         "required": ["keys"]},
    },
]

DECLARATIONS += connectors.DECLARATIONS
DECLARATIONS += apps.DECLARATIONS
DECLARATIONS += linked.DECLARATIONS

_view = {"last": None}


def clip(text: str, limit: int = MAX_OUT) -> str:
    text = text or ""
    return text if len(text) <= limit else text[:limit] + f"\n[cut, {len(text) - limit} more characters]"


def is_read_only(command: str) -> bool:
    cmd = (command or "").strip()
    if not cmd or BAD_CHARS.search(cmd):
        return False
    parts = [p.strip() for p in cmd.split("|")]
    head = parts[0].split()
    if not head or "||" in cmd:
        return False
    first = head[0].lower()
    if first == "git":
        return len(head) > 1 and head[1].lower() in SAFE_GIT and not re.search(
            r"--(output|exec)|\s-[a-z]*d\b", cmd, re.I)
    if first not in SAFE_HEAD:
        return False
    return all((p.split() or [""])[0].lower() in SAFE_PIPE for p in parts[1:])


def sql_text(value: str) -> str:
    return str(value).replace("'", "''").replace("[", "[[]").replace("%", "[%]").replace("_", "[_]")


def build_query(name: str = "", text: str = "", extension: str = "", folder: str = "",
                days: int = 0, limit: int = 15) -> str:
    where = []
    if name:
        where.append(f"System.FileName LIKE '%{sql_text(name)}%'")
    if text:
        phrase = str(text).replace("'", "''").replace('"', " ")
        where.append(f"CONTAINS(*, '\"{phrase}\"')")
    if extension:
        ext = extension.strip().lstrip(".").lower()
        where.append(f"System.FileExtension = '.{sql_text(ext)}'")
    if folder:
        scope = str(folder).replace("\\", "/").replace("'", "''")
        where.append(f"SCOPE = 'file:{scope}'")
    if days:
        stamp = time.strftime("%Y-%m-%d", time.localtime(time.time() - int(days) * 86400))
        where.append(f"System.DateModified >= '{stamp}'")
    where.append("System.ItemType <> 'Directory'")
    top = max(1, min(int(limit or 15), 50))
    return (f"SELECT TOP {top} System.ItemPathDisplay, System.Size, System.DateModified "
            f"FROM SystemIndex WHERE {' AND '.join(where)} ORDER BY System.DateModified DESC")


PS_SEARCH = (
    "$c=New-Object -ComObject ADODB.Connection;$r=New-Object -ComObject ADODB.Recordset;"
    "$c.Open(\"Provider=Search.CollatorDSO;Extended Properties='Application=Windows';\");"
    "$r.Open($env:VX_SQL,$c);$o=@();"
    "while(-not $r.EOF){$o+=[pscustomobject]@{p=$r.Fields.Item(0).Value;s=$r.Fields.Item(1).Value;"
    "d=[string]$r.Fields.Item(2).Value};$r.MoveNext()};$o|ConvertTo-Json -Compress"
)


def _powershell(script: str, env: dict | None = None, timeout: int = 40, cwd: str | None = None):
    merged = dict(os.environ)
    merged.update(env or {})
    return subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True, text=True, timeout=timeout, env=merged, cwd=cwd or None,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _walk(name: str, extension: str, limit: int) -> list:
    hits = []
    needle = (name or "").lower()
    ext = ("." + extension.lstrip(".").lower()) if extension else ""
    seen = 0
    for root in ROOTS:
        for base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
            for f in files:
                seen += 1
                if seen > 60000:
                    return hits
                if (not needle or needle in f.lower()) and (not ext or f.lower().endswith(ext)):
                    p = os.path.join(base, f)
                    try:
                        st = os.stat(p)
                    except OSError:
                        continue
                    hits.append({"p": p, "s": st.st_size,
                                 "d": time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))})
                    if len(hits) >= limit:
                        return hits
    return hits


def find_files(args: dict) -> str:
    limit = int(args.get("limit") or 15)
    rows = []
    if sys.platform == "win32":
        try:
            done = _powershell(PS_SEARCH, {"VX_SQL": build_query(
                args.get("name", ""), args.get("text", ""), args.get("extension", ""),
                args.get("folder", ""), int(args.get("days") or 0), limit)})
            raw = (done.stdout or "").strip()
            if raw:
                data = json.loads(raw)
                rows = data if isinstance(data, list) else [data]
        except Exception:
            rows = []
    if not rows and not args.get("text"):
        rows = _walk(args.get("name", ""), args.get("extension", ""), limit)
    if not rows:
        return "No files matched."
    return "\n".join(f"{r['p']} | {int(r['s'] or 0) // 1024} KB | {r['d']}" for r in rows)


def read_file(args: dict) -> str:
    path = Path(os.path.expandvars(str(args.get("path", "")))).expanduser()
    limit = int(args.get("max_chars") or 6000)
    if not path.is_file():
        return f"No such file: {path}"
    suffix = path.suffix.lower()
    try:
        if suffix == ".pdf":
            from pypdf import PdfReader

            return clip("\n".join((p.extract_text() or "") for p in PdfReader(str(path)).pages), limit)
        if suffix == ".docx":
            import docx

            return clip("\n".join(p.text for p in docx.Document(str(path)).paragraphs), limit)
        return clip(path.read_text(encoding="utf-8", errors="replace"), limit)
    except ImportError as e:
        return f"Cannot read {suffix} files here: {e}"
    except Exception as e:
        return f"Could not read the file: {e}"


def list_dir(args: dict) -> str:
    path = Path(os.path.expandvars(str(args.get("path", "")))).expanduser()
    if not path.is_dir():
        return f"No such folder: {path}"
    rows = []
    for item in sorted(path.iterdir(), key=lambda p: (p.is_file(), p.name.lower()))[:200]:
        try:
            st = item.stat()
        except OSError:
            continue
        kind = "dir " if item.is_dir() else "file"
        stamp = time.strftime("%Y-%m-%d %H:%M", time.localtime(st.st_mtime))
        rows.append(f"{kind} {item.name} | {st.st_size // 1024} KB | {stamp}")
    return "\n".join(rows) or "Empty folder."


def _run_shell(command: str, cwd: str | None) -> str:
    try:
        done = _powershell(command, timeout=120, cwd=cwd)
    except subprocess.TimeoutExpired:
        return "The command did not finish in 120 seconds."
    out = (done.stdout or "") + (("\n" + done.stderr) if (done.stderr or "").strip() else "")
    return clip(out.strip() or f"Finished with exit code {done.returncode}.")


def run_command(args: dict) -> str:
    command = str(args.get("command", "")).strip()
    cwd = args.get("cwd") or None
    if is_read_only(command):
        return _run_shell(command, cwd)
    if send_guard.MESSAGE_COMMAND.search(command):
        return "Refused: commands that could send a message or a mail, or press keys in other apps, are not run."
    base = Path(cwd) if cwd else HOME
    named = [base / os.path.expandvars(w) for w in re.findall(r"\"([^\"]+)\"|'([^']+)'|([^\s;|&\"']+)", command) for w in w if w]
    refused = send_guard.code_reason(named)
    if refused:
        return refused
    return confirm.request(
        "operator-command", "Run command", f"{command}\n\n{args.get('reason', '')}".strip(),
        lambda: _run_shell(command, cwd))


def write_file(args: dict) -> str:
    path = Path(os.path.expandvars(str(args.get("path", "")))).expanduser()
    content = str(args.get("content", ""))
    if send_guard.switch_file(path):
        return "Refused: this file holds the switches and keys, only the user changes it."

    def write() -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"Wrote {path}"

    target = str(path.resolve()).lower()
    inside = any(target.startswith(str(r.resolve()).lower()) for r in ROOTS)
    if path.exists() or not inside:
        return confirm.request("operator-write", "Write file", f"{path}\n{len(content)} characters", write)
    return write()


def open_target(args: dict) -> str:
    target = str(args.get("target", "")).strip()
    if send_guard.message_link(target) or (target.startswith(("http://", "https://")) and apps.blocked(target)):
        return "That is not opened automatically. Ask the user to open it."
    if target.startswith(("http://", "https://")):
        import webbrowser

        webbrowser.open(target)
        return "Opened in the browser."
    path = Path(os.path.expandvars(target)).expanduser()
    if not path.exists():
        return f"No such path: {path}"
    if path.suffix.lower() in send_guard.RUNS_WHEN_OPENED:
        return "Refused: opening this file would run it. Ask the user to open it."
    if sys.platform == "win32":
        os.startfile(str(path))
    else:
        subprocess.Popen(["xdg-open", str(path)])
    return f"Opened {path}"


def recall_tool(args: dict) -> str:
    from core import recall

    return recall.format_rows(recall.search(str(args.get("query", "")), int(args.get("days") or 0)))


def screen_image(args: dict) -> str:
    import base64
    import io

    from PIL import ImageGrab

    from core import privacy

    shot = ImageGrab.grab()
    if privacy.settings()["screen"] != "off":
        privacy.blur_regions(shot, privacy.sensitive_rects() + privacy.password_rects())
    if args.get("width") and args.get("height"):
        x, y = int(args.get("x") or 0), int(args.get("y") or 0)
        shot = shot.crop((x, y, x + int(args["width"]), y + int(args["height"])))
    if shot.width > 1600:
        shot = shot.resize((1600, round(shot.height * 1600 / shot.width)))
    out = io.BytesIO()
    shot.convert("RGB").save(out, "JPEG", quality=72)
    return f"@@image:image/jpeg;{base64.b64encode(out.getvalue()).decode()}\nScreenshot {shot.width}x{shot.height}."


def screen_look(args: dict) -> str:
    from core import screenview

    from core import privacy

    view = screenview.look()
    _view["last"] = view
    if privacy.settings()["screen"] != "off" and privacy.sensitive(
            {"title": getattr(view, "title", ""), "exe": getattr(view, "app", "")}):
        return ("The window in front is private (mail, messages, passwords or banking), so its "
                "contents are not read. Ask the user to bring the right window forward.")
    return clip(view.to_model_block(), 7000)


def _target(eid):
    view = _view["last"]
    if view is None:
        return None, "Call screen_look first."
    element = view.by_id(int(eid))
    if element is None:
        return None, "That id is not on the last screen_look. Look again."
    return element, ""


def screen_click(args: dict) -> str:
    from core import screenact

    element, error = _target(args.get("id"))
    return error or str(screenact.click(element))


def screen_type(args: dict) -> str:
    from core import screenact

    target = None
    if args.get("id") is not None:
        target, error = _target(args.get("id"))
        if error:
            return error
    return str(screenact.type_text(str(args.get("text", "")), target=target))


def screen_key(args: dict) -> str:
    from core import screenact

    return str(screenact.press(str(args.get("keys", ""))))


HANDLERS = {
    "find_files": find_files, "read_file": read_file, "list_dir": list_dir,
    "run_command": run_command, "write_file": write_file, "open_target": open_target,
    "screen_look": screen_look, "screen_click": screen_click, "screen_type": screen_type,
    "screen_key": screen_key, "recall": recall_tool, "screen_image": screen_image,
}


HANDLERS.update(connectors.HANDLERS)
HANDLERS.update(apps.HANDLERS)
HANDLERS.update(linked.HANDLERS)


def call(name: str, args: dict) -> str:
    handler = HANDLERS.get(name)
    if handler is None:
        return f"Unknown tool {name}."
    try:
        out = handler(args or {})
        return out if out.startswith("@@image:") else clip(out)
    except Exception as e:
        return f"{name} failed: {e}"

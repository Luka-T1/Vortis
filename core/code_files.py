from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Optional

from core import gemini
from core.user_dirs import folder as _user_folder


def _coding_provider() -> str:
    """The service chosen under ENGINE & PROVIDERS → CODING, or ''."""
    try:
        from memory.config_manager import get_coding_provider
        return get_coding_provider()
    except Exception:
        return ""


def _get_model(model_name: str = gemini.SMART):
    """Planning and writing whole files — the reasoning tier, and a long
    deadline because the answer is a source file rather than a sentence.

    A coding model chosen in the panel is tried first, with the Gemini ladder
    behind it. Its deadline is longer still: a reasoning model thinks before
    it writes, and a whole file from one routinely takes past a minute."""
    provider = _coding_provider()

    class _W:
        def generate_content(self, contents):
            resp = gemini.call(contents, tier=model_name,
                               timeout_ms=180000 if provider else 60000,
                               provider=provider)
            if resp is None:
                raise RuntimeError("every model on the ladder failed")
            return resp

    return _W()


def _strip_fences(text: str) -> str:
    # A reasoning model's thinking, when a server passes it through inline.
    # Saved to disk it is a syntax error on line one of every file.
    text = re.sub(r"(?is)<think(?:ing)?>.*?</think(?:ing)?>", "", text or "")
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z]*\r?\n?", "", text)
    text = re.sub(r"\r?\n?```\s*$", "", text)
    return text.strip()


def _vscode_executable(project_dir: Path) -> Optional[str]:
    found = [shutil.which("code")]
    local = Path.home() / "AppData" / "Local" / "Programs" / "Microsoft VS Code"
    found += [str(local / "Code.exe"), str(local / "bin" / "code.cmd"),
              r"C:\Program Files\Microsoft VS Code\Code.exe",
              r"C:\Program Files\Microsoft VS Code\bin\code.cmd"]
    for item in found:
        if not item:
            continue
        path = Path(item)
        if not path.is_file():
            continue
        if path.suffix.lower() in (".cmd", ".bat"):
            exe = path.parent.parent / "Code.exe"
            if exe.is_file():
                return str(exe)
            if re.search(r'[&|<>^%!"]', str(project_dir)):
                continue
        return str(path)
    return None


_SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "venv", ".venv", "env",
              "__pycache__", ".mypy_cache", ".pytest_cache", "dist", "build",
              ".idea", ".vscode", ".next", "target", ".jarvis_backup"}


def _refusal(folder: Path) -> str:
    """Why this folder must not be handed to a model to rewrite, or ''."""
    home = Path.home().resolve()
    if folder == home or folder.parent == folder:
        return "That is your whole home folder or a drive — pick a project folder inside it, sir."
    low = str(folder).lower().replace("\\", "/")
    for bad in ("/windows", "/program files", "/programdata", "/usr/", "/system/"):
        if bad in low + "/":
            return "That is a system folder, sir — I will not let a model rewrite it."
    if folder in {(home / n).resolve() for n in ("Desktop", "Documents", "Downloads")} | {
            _user_folder(n).resolve() for n in ("desktop", "documents", "downloads")}:
        return "That is a whole personal folder, sir — pick the project folder inside it."
    return ""


def _safe_rel(folder: Path, rel: str) -> str | None:
    """A model-supplied path, as a clean relative path inside the folder, or
    None if it points anywhere else."""
    rel = str(rel or "").strip().replace("\\", "/").lstrip("/")
    if not rel or rel.startswith("~") or ":" in rel:
        return None
    parts = Path(rel).parts
    if ".." in parts or any(p in _SKIP_DIRS for p in parts):
        return None
    try:
        (folder / rel).resolve().relative_to(folder)
    except (ValueError, OSError):
        return None
    return Path(rel).as_posix()


_PLACEHOLDER = re.compile(
    r"(rest of (the )?(file|code)|remaining code|unchanged code|code unchanged|"
    r"same as before|existing code here|\.\.\. ?\(?unchanged)", re.IGNORECASE)


def _rejected(rel: str, old: str, new: str) -> str:
    """Why a new version of a file must not be saved, or ''."""
    if _looks_truncated(old, new):
        return "the model returned an incomplete file"
    from core.code_checks import dropped_data
    lost = dropped_data(rel, old, new) if old else ""
    if lost:
        return f"the new version silently drops existing settings ({lost})"
    return ""


def _looks_truncated(old: str, new: str) -> bool:
    """A model that answers with "# rest of the file unchanged" has not written
    the file — saving it would delete everything that comment stands for."""
    if not new.strip():
        return True
    if _PLACEHOLDER.search(new) and not _PLACEHOLDER.search(old or ""):
        return True
    return bool(old) and len(old) > 2000 and len(new) < len(old) * 0.3


def _syntax_error(rel: str, text: str) -> str:
    """'' when the file parses, else the error. Only formats that can be
    checked without running anything."""
    try:
        if rel.endswith(".py"):
            compile(text, rel, "exec")
        elif rel.endswith(".json"):
            json.loads(text)
    except SyntaxError as e:
        return f"{type(e).__name__}: {e.msg} (line {e.lineno})"
    except ValueError as e:
        return f"invalid JSON: {e}"
    return ""

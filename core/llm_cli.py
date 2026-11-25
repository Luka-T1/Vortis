from __future__ import annotations

import json
import re
import shutil
import subprocess
from pathlib import Path

NO_TOOLS = ("Bash", "Write", "Edit", "WebFetch", "WebSearch", "Read", "Glob", "Grep", "Task", "NotebookEdit")


def available() -> bool:
    return shutil.which("claude") is not None


def ask(prompt: str, allowed: tuple = (), model: str = "sonnet", timeout: float = 180,
        cwd: Path | None = None) -> str:
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("the claude command is not installed")
    blocked = tuple(t for t in NO_TOOLS if t not in allowed)
    cmd = [exe, "-p", prompt, "--output-format", "text", "--model", model]
    if allowed:
        cmd += ["--allowedTools", *allowed]
    cmd += ["--disallowedTools", *blocked]
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=timeout, cwd=str(cwd or Path.home()),
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    text = (done.stdout or "").strip()
    if done.returncode != 0 or not text:
        raise RuntimeError((done.stderr or "no answer").strip()[-300:])
    return text


def extract_json(text: str):
    fenced = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if fenced:
        text = fenced.group(1)
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        raise ValueError("no JSON in the answer")
    start = min(starts)
    closer = "}" if text[start] == "{" else "]"
    end = text.rfind(closer)
    if end < start:
        raise ValueError("unfinished JSON in the answer")
    return json.loads(text[start:end + 1])


def ask_json(prompt: str, **kw):
    return extract_json(ask(prompt + "\n\nReply with JSON only.", **kw))

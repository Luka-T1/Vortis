"""Split one spoken request into ordered steps and decide who does each one."""
from __future__ import annotations

import re

QUICK = ("open ", "play", "pause", "resume", "volume", "mute", "unmute", "what time", "the time",
         "weather", "close ", "next song", "previous song", "skip", "louder", "quieter", "brightness",
         "remind me", "timer", "pomodoro", "lock ")
DEEP = ("calculate", "derive", "prove", "analyse", "analyze", "optimise", "optimize", "estimate",
        "how strong", "stress", "simulate", "engineering")
OPERATE = ("find", "file", "folder", "read ", "check ", "summar", "spreadsheet", "excel", "word ",
           "document", "report", "table", "email", "mail", "draft", "screen", "project", "repo",
           "install", "inventor", "model ", "compare", "download", "search for", "fix ", "test")
SPLIT = re.compile(r"\s*(?:;|,?\s+and then\s+|,?\s+then\s+|,\s*after that\s*,?\s*|\.\s+(?:then\s+|also\s+)?"
                   r"|,?\s+and also\s+|,?\s+after that\s+|,\s+(?=(?:also|and)\s))\s*", re.I)
KINDS = ("quick", "operate", "deep")


def split(request: str) -> list[str]:
    parts = [p.strip(" ,.;") for p in SPLIT.split(" ".join(str(request or "").split()))]
    out = []
    for p in parts:
        p = re.sub(r"^(?:and|also|then)\s+", "", p, flags=re.I).strip()
        if p:
            out.append(p[:1].upper() + p[1:])
    return out


def classify(step: str) -> str:
    s = f" {step.lower()} "
    if any(k in s for k in DEEP):
        return "deep"
    if any(k in s for k in OPERATE):
        return "operate"
    return "quick"


def heuristic(request: str) -> list[dict]:
    return [{"text": t, "kind": classify(t)} for t in split(request)]


PROMPT = (
    "Split the user's request into the smallest ordered list of steps a voice assistant should do. "
    "Keep each step self-contained with every name and number from the request. kind: quick = one "
    "simple command (open an app, media, volume, time, weather, a reminder); operate = several steps "
    "on the computer, files, documents, email, projects or the screen; deep = hard maths or "
    "engineering analysis. Reply with JSON only: {\"steps\": [{\"text\": \"...\", \"kind\": \"quick\"}]}. "
    "Request: ")


def plan(request: str, use_model: bool = True) -> list[dict]:
    steps = heuristic(request)
    if not use_model:
        return steps
    try:
        from core import gemini
        data = gemini.as_json(PROMPT + request, tier=gemini.FAST, default=None)
    except Exception:
        data = None
    rows = data.get("steps") if isinstance(data, dict) else None
    if isinstance(rows, list):
        clean = [{"text": str(r.get("text") or "").strip(),
                  "kind": r.get("kind") if r.get("kind") in KINDS else classify(str(r.get("text") or ""))}
                 for r in rows if isinstance(r, dict) and str(r.get("text") or "").strip()]
        if clean:
            return clean[:8]
    return steps[:8]


MARK = {"todo": " ", "running": "~", "done": "x", "failed": "!"}


def markdown(steps: list[dict], title: str = "Plan") -> str:
    lines = [f"## {title}", ""]
    for i, s in enumerate(steps, 1):
        who = {"quick": "", "operate": " (Operator)", "deep": " (deep)"}[s["kind"]]
        note = f": {s['note']}" if s.get("note") else ""
        lines.append(f"- [{MARK[s.get('status', 'todo')]}] {i}. {s['text']}{who}{note}")
    return "\n".join(lines)

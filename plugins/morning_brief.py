"""Morning brief: today's calendar, mail that needs an answer (drafts only),
priorities and one thing worth knowing, shown on screen and read aloud."""
from __future__ import annotations

import shutil
import subprocess
import threading
import time
from pathlib import Path

from core import profile

PLUGIN = {
    "name": "morning_brief",
    "description": (
        "Prepare the user's morning brief from their Google Calendar, Gmail and "
        "priorities list: today's schedule, mail that needs a reply (reply drafts "
        "are saved in Gmail, never sent), the top priorities and one thing worth "
        "knowing today. Use it when the user asks for the brief, the plan for the "
        "day or what is on today. It works in the background: tell the user in a "
        "few words that you are preparing it. The brief is shown on screen and "
        "you will be asked to read it when it is ready."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "language": {"type": "STRING", "description": "The language the user is speaking, e.g. Serbian"},
            "drafts": {"type": "BOOLEAN", "description": "Save reply drafts in Gmail (default true)"},
        },
    },
}

HOME = Path.home() / ".vortis"
PRIORITIES = HOME / "priorities.md"
BRIEFS = HOME / "briefs"
ALLOWED = ("mcp__claude_ai_Google_Calendar", "mcp__claude_ai_Gmail", "WebSearch", "Read")
BLOCKED = (
    "mcp__claude_ai_Gmail__send_message", "mcp__claude_ai_Gmail__reply",
    "mcp__claude_ai_Gmail__forward", "mcp__claude_ai_Gmail__send_draft",
    "mcp__claude_ai_Gmail__trash_message", "mcp__claude_ai_Gmail__trash_thread",
    "mcp__claude_ai_Gmail__delete_draft", "mcp__claude_ai_Gmail__mark_message_spam",
    "mcp__claude_ai_Gmail__mark_thread_spam", "mcp__claude_ai_Gmail__delete_label",
    "mcp__claude_ai_Google_Calendar__create_event", "mcp__claude_ai_Google_Calendar__update_event",
    "mcp__claude_ai_Google_Calendar__delete_event", "mcp__claude_ai_Google_Calendar__respond_to_event",
    "Bash", "Write", "Edit", "NotebookEdit", "WebFetch",
)


def _prompt(language: str, drafts: bool) -> str:
    today = time.strftime("%A %d %B %Y")
    priorities = PRIORITIES.read_text(encoding="utf-8").strip() if PRIORITIES.exists() else ""
    mail = ("For each email that clearly needs a reply from the user, save a short reply "
            "as a Gmail DRAFT with create_draft. Never send, reply, forward or delete anything."
            if drafts else "Do not create drafts. Never send, reply, forward or delete anything.")
    parts = [
        f"Prepare the user's morning brief for {today}. Write it in {language}.",
        "1. Read today's events from Google Calendar (all calendars). Merge exact duplicates.",
        "2. Search Gmail for unread or important threads from the last 24 hours that need the user. "
        + mail,
        "3. Rank today's top three priorities using the user's profile, the priorities list and "
        "today's calendar.",
        "4. Find one thing worth knowing today that fits the user's work (one web search at most).",
        "Reply with two or three short spoken sentences that give the essence, then a line with "
        "three dashes, then the full brief in Markdown with the headings Schedule, Mail, "
        "Priorities and One thing to know. Name each draft you saved. Do not invent events or mail.",
    ]
    if profile.load():
        parts.append("User profile:\n" + profile.load())
    if priorities:
        parts.append("Priorities list:\n" + priorities[:3000])
    return "\n\n".join(parts)


def _claude() -> str | None:
    return shutil.which("claude")


def build(language: str = "Serbian", drafts: bool = True, timeout: float = 420) -> str:
    exe = _claude()
    if not exe:
        raise RuntimeError("the claude command is not installed")
    cmd = [exe, "-p", _prompt(language, drafts), "--output-format", "text",
           "--allowedTools", *ALLOWED, "--disallowedTools", *BLOCKED]
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, cwd=str(HOME if HOME.exists() else Path.home()))
    text = (done.stdout or "").strip()
    if done.returncode != 0 or not text:
        raise RuntimeError((done.stderr or "no answer").strip()[-300:])
    BRIEFS.mkdir(parents=True, exist_ok=True)
    (BRIEFS / f"{time.strftime('%Y-%m-%d')}.md").write_text(text, encoding="utf-8")
    return text


def _say(player, instruction: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(instruction)


def _work(language: str, drafts: bool, player) -> None:
    lang = language or "Serbian"
    try:
        text = build(lang, drafts)
    except Exception as e:
        if player:
            player.write_log(f"SYS: morning brief failed: {e}")
        _say(player, f"The morning brief could not be prepared ({e}). Tell the user briefly in {lang}.")
        return
    spoken, _, detail = text.partition("\n---")
    if player:
        try:
            player.show_content("Morning brief", detail.strip() or text)
        except Exception:
            pass
    _say(player, ("The morning brief is ready and is on the screen. Read this to the user now, "
                  f"naturally, in {lang}, without adding to it: {(spoken.strip() or detail[:600])}"))


def run(parameters: dict, player=None, session_memory=None) -> str:
    language = str(parameters.get("language") or "Serbian").strip()
    drafts = parameters.get("drafts")
    drafts = True if drafts is None else bool(drafts)
    if player:
        try:
            player.write_log("SYS: preparing the morning brief")
        except Exception:
            pass
    threading.Thread(target=_work, args=(language, drafts, player),
                     daemon=True, name="morning-brief").start()
    return ("Started. The brief is being prepared in the background and will be shown on "
            "screen and handed to you to read when it is ready. Tell the user in a few words "
            "that you are preparing it.")

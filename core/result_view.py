"""Puts the answer of tools that only return text on the HUD.

Most tools show their own result. The ones here used to be spoken only, and the
user wants to see every result he asks for without being asked about it.
"""
from __future__ import annotations

import ast
import re

# tool -> (title, the actions that produce something to look at; None = always)
TOOLS = {
    "weather_report": ("Weather", None),
    "flight_finder": ("Flights", None),
    "routine_answers": ("Duet", None),
    "github_inbox": ("GitHub", None),
    "claude_usage": ("Claude usage", None),
    "system_status": ("System", None),
    "shopping_list": ("Shopping list", ("list", "spent")),
    "health_log": ("Health", ("today",)),
    "reports": ("Reports", ("list",)),
    "inventor": ("Inventor", ("versions", "version_compare")),
    "task_control": ("Tasks", ("list", "status")),
}

# Sentences meant for the model, and answers that are really a failure or a question.
_FOR_MODEL = re.compile(r"\n(?:The user asked about:|This report holds).*", re.DOTALL)
_NOTHING = re.compile(r"^(?:status=|please provide|could not|flight search failed|ask the user|"
                      r"this is not a question|the routine files could not|unknown action|"
                      r"shopping list failed|health log failed|no claude usage|not done)", re.IGNORECASE)


def _readings(text: str) -> str:
    """The system reading arrives as a printed dict; one line per value."""
    try:
        data = ast.literal_eval(text)
    except (ValueError, SyntaxError):
        return text
    if not isinstance(data, dict):
        return text
    return "\n".join(f"- {k.replace('_', ' ')}: {v}" for k, v in data.items() if v is not None)


def text_for(tool: str, args: dict, result: str) -> tuple[str, str] | None:
    """(title, text) to show, or None when there is nothing to look at."""
    entry = TOOLS.get(tool)
    if entry is None:
        return None
    title, actions = entry
    if actions is not None and str((args or {}).get("action") or actions[0]).strip().lower() not in actions:
        return None
    from core import outcome

    text = _FOR_MODEL.sub("", outcome.unwrap(str(result or ""))).strip()
    if tool == "system_status":
        text = _readings(text)
    return None if not text or _NOTHING.match(text) else (title, text)


def show(tool: str, args: dict, result: str, player=None) -> bool:
    found = text_for(tool, args, result)
    if found is None or player is None:
        return False
    title, text = found
    try:
        if getattr(getattr(player, "_win", None), "web_hud", None) is not None:
            from gui import web_hud

            web_hud.show_doc(title, text=text)
        else:
            player.show_content(title, text)
    except Exception as e:
        print(f"[HUD] result of {tool} not shown: {e}")
        return False
    return True

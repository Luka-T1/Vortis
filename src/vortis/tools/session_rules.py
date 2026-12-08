"""Tool for setting standing instructions and the reply language by voice."""

from __future__ import annotations

from typing import Any, Optional

from vortis.core.registry import ToolRegistry
from vortis.core.types import ToolResult
from vortis.prompt.session_rules import SessionRules
from vortis.tools._stubs import BaseTool, ToolSpec

_ACTIONS = ("add", "remove", "list", "clear", "language", "quiet")


@ToolRegistry.register("session_rules")
class SessionRulesTool(BaseTool):
    """Keep standing instructions that outlive reconnects and restarts."""

    tool_id = "session_rules"

    def __init__(self, store: Optional[SessionRules] = None) -> None:
        self._store = store

    @property
    def store(self) -> SessionRules:
        if self._store is None:
            self._store = SessionRules()
        return self._store

    @property
    def spec(self) -> ToolSpec:
        return ToolSpec(
            name="session_rules",
            description=(
                "Standing instructions for this session, kept across restarts"
                " until six idle hours pass. Use 'add' when the user says how"
                " you should behave from now on ('always answer briefly',"
                " 'call me by my first name'); 'remove' drops rules containing"
                " the text; 'list' reads them; 'clear' drops all; 'language'"
                " sets the reply language; 'quiet' turns quiet mode on or off."
            ),
            parameters={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": list(_ACTIONS)},
                    "text": {
                        "type": "string",
                        "description": "Rule to add, text to remove, or language",
                    },
                    "on": {
                        "type": "boolean",
                        "description": "For quiet: true to turn it on",
                    },
                },
                "required": ["action"],
            },
            category="assistant",
        )

    def _result(self, text: str, success: bool = True) -> ToolResult:
        return ToolResult(tool_name="session_rules", content=text, success=success)

    def execute(self, **params: Any) -> ToolResult:
        action = str(params.get("action") or "").strip().lower()
        text = str(params.get("text") or "").strip()
        store = self.store
        try:
            if action == "add":
                added = store.add(text)
                return self._result(
                    "Rule saved." if added else "That rule is already set."
                )
            if action == "remove":
                gone = store.remove(text)
                if not gone:
                    return self._result("No rule matches that.", success=False)
                return self._result(f"Removed {len(gone)} rule(s).")
            if action == "list":
                state = store.state()
                lines = [f"- {r}" for r in state["rules"]] or ["No standing rules."]
                if state["language"]:
                    lines.append(f"Language: {state['language']}.")
                if state["quiet"]:
                    lines.append("Quiet mode is on.")
                return self._result("\n".join(lines))
            if action == "clear":
                return self._result(f"Cleared {store.clear()} rule(s).")
            if action == "language":
                store.set_language(text)
                if text:
                    return self._result(f"Replies will be in {text}.")
                return self._result("Reply language reset to the default.")
            if action == "quiet":
                on = bool(params.get("on", True))
                store.set_quiet(on)
                return self._result("Quiet mode on." if on else "Quiet mode off.")
        except ValueError as exc:
            return self._result(str(exc), success=False)
        return self._result(
            f"Unknown action. Use one of: {', '.join(_ACTIONS)}.", success=False
        )


__all__ = ["SessionRulesTool"]

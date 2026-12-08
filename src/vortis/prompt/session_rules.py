"""Standing instructions the user gives for the current session."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

IDLE_RESET_SECONDS = 6 * 3600
MAX_RULES = 12
MAX_RULE_CHARS = 300
MAX_LANGUAGE_CHARS = 40

SERBIAN_GUIDANCE = (
    "Serbian means standard Serbian as spoken in Belgrade: ekavian, never"
    " ijekavian, and never Croatian or Bosnian words. Say mleko, vreme, hleb,"
    " reka, dete, lepo, voz, hiljada, tačno, šta, ko, nedelja, porodica, kafa,"
    " računar, never mlijeko, vrijeme, kruh, rijeka, dijete, lijepo, vlak,"
    " tisuća, točno, što, tko, tjedan, obitelj, kava, računalo. Prefer 'da' with"
    " the present tense (moram da proverim). Months are januar, februar, mart."
    " Written text uses Serbian Latin script."
)

_SERBIAN_NAMES = {"serbian", "srpski", "sr", "sr-rs", "sr_rs", "српски"}
_lock = threading.Lock()


def default_path() -> Path:
    from vortis.core.config import get_data_dir

    return get_data_dir() / "session_rules.json"


def is_serbian(language: str) -> bool:
    return language.strip().lower() in _SERBIAN_NAMES


def _empty() -> Dict[str, Any]:
    return {"rules": [], "language": "", "quiet": False, "touched": 0.0}


class SessionRules:
    """Rules, language and quiet mode that last until the session goes idle."""

    def __init__(self, path: Optional[Path] = None, clock=time.time) -> None:
        self.path = path or default_path()
        self._clock = clock

    def _load(self) -> Dict[str, Any]:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return _empty()
        if not isinstance(data, dict):
            return _empty()
        touched = float(data.get("touched") or 0)
        if self._clock() - touched > IDLE_RESET_SECONDS:
            return _empty()
        rules = [
            str(r).strip()[:MAX_RULE_CHARS]
            for r in data.get("rules") or []
            if str(r).strip()
        ]
        return {
            "rules": rules[:MAX_RULES],
            "language": str(data.get("language") or "").strip()[:MAX_LANGUAGE_CHARS],
            "quiet": bool(data.get("quiet")),
            "touched": touched,
        }

    def _save(self, data: Dict[str, Any]) -> None:
        data["touched"] = self._clock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def state(self) -> Dict[str, Any]:
        with _lock:
            return self._load()

    def rules(self) -> List[str]:
        return self.state()["rules"]

    def add(self, rule: str) -> bool:
        rule = rule.strip()[:MAX_RULE_CHARS]
        if not rule:
            raise ValueError("the rule is empty")
        with _lock:
            data = self._load()
            if any(r.lower() == rule.lower() for r in data["rules"]):
                self._save(data)
                return False
            data["rules"] = (data["rules"] + [rule])[-MAX_RULES:]
            self._save(data)
            return True

    def remove(self, text: str) -> List[str]:
        needle = text.strip().lower()
        if not needle:
            return []
        with _lock:
            data = self._load()
            gone = [r for r in data["rules"] if needle in r.lower()]
            data["rules"] = [r for r in data["rules"] if r not in gone]
            self._save(data)
            return gone

    def clear(self) -> int:
        with _lock:
            data = self._load()
            count = len(data["rules"])
            data.update(rules=[], quiet=False)
            self._save(data)
            return count

    def set_language(self, language: str) -> None:
        with _lock:
            data = self._load()
            data["language"] = language.strip()[:MAX_LANGUAGE_CHARS]
            self._save(data)

    def set_quiet(self, quiet: bool) -> None:
        with _lock:
            data = self._load()
            data["quiet"] = bool(quiet)
            self._save(data)

    def section(self) -> str:
        data = self.state()
        lines: List[str] = []
        if data["language"]:
            lines.append(
                f"Answer in {data['language']} until the user changes it,"
                " whatever language the tools or documents use."
            )
            if is_serbian(data["language"]):
                lines.append(SERBIAN_GUIDANCE)
        if data["quiet"]:
            lines.append(
                "The user asked for quiet: reply only when spoken to directly"
                " and keep replies to a sentence."
            )
        if data["rules"]:
            lines.append("Follow these standing instructions from the user:")
            lines.extend(f"- {rule}" for rule in data["rules"])
        if not lines:
            return ""
        return "## Session Rules\n\n" + "\n".join(lines)


def current_section() -> str:
    try:
        return SessionRules().section()
    except Exception:
        return ""


__all__ = ["SERBIAN_GUIDANCE", "SessionRules", "current_section", "is_serbian"]

"""What the assistant can do, and a first-steps checklist that ticks itself from real evidence."""
from __future__ import annotations

import json
import time
from pathlib import Path

from core.files import atomic_write

BASE = Path.home() / ".vortis"
MARKS = BASE / "first_steps.json"

CAPABILITIES = [
    ("Talk", "Answers by voice, remembers what was said and recalls it later."),
    ("Operator", "Multi-step jobs on the PC: finds and reads files, runs commands, works from the screen."),
    ("Engineering", "Hard maths and analysis with deep thinking, charts, Inventor parts and the hologram."),
    ("Documents", "Builds Excel and Word files with real calculations instead of guesses."),
    ("Developer", "Works on projects in the workplace folder: reads code, runs tests, proposes changes."),
    ("Routines", "Reminders and routines from one sentence and a morning brief."),
    ("Focus", "Pomodoro and focus blocks; reminders wait for the break."),
    ("Modes", "Study, work and rest modes by voice, and an evening report of the day."),
    ("Away", "Locking the PC holds everything for a catch-up on return."),
    ("Screens", "Shows results on the HUD, the TV and the phone; hand gestures drive the desktop."),
]

STEPS = [
    ("talk", "Have a first conversation", "Say anything after the wake word."),
    ("routine", "Create a routine by voice", "\"Remind me every weekday at 8:30 to check mail.\""),
    ("operator", "Hand a job to the Operator", "\"Find my latest report and summarise it.\""),
    ("document", "Make a spreadsheet or document", "\"Make a table of this month's expenses.\""),
    ("pomodoro", "Run a pomodoro", "\"Start a pomodoro on the thesis.\""),
    ("away", "Use away mode", "Lock the PC, come back, hear the catch-up."),
    ("brief", "Get a morning brief", "\"Give me the morning brief.\""),
    ("gestures", "Control the HUD by hand", "Raise a hand in front of the webcam."),
    ("phone", "Open the HUD on the phone", "\"Show the HUD on my phone.\""),
    ("tv", "Send something to the TV", "\"Put this on the TV.\""),
]


def _marks(path: Path | None = None) -> dict:
    try:
        data = json.loads(Path(path or MARKS).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def mark(key: str, path: Path | None = None) -> None:
    target = Path(path or MARKS)
    data = _marks(target)
    if key in data:
        return
    data[key] = time.time()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(target, json.dumps(data))
    except Exception:
        pass


def _nonempty(path: Path, pattern: str = "*") -> bool:
    try:
        return path.is_dir() and any(path.glob(pattern))
    except Exception:
        return False


def _routine_made(base: Path) -> bool:
    try:
        from core.routines.desktop import routines_path
        doc = json.loads(routines_path().read_text(encoding="utf-8"))
        return any(not r.get("system") for r in doc.get("routines", []))
    except Exception:
        return False


def _tv_set() -> bool:
    try:
        from memory.config_manager import load_api_keys
        return bool(str(load_api_keys().get("tv_adb") or "").strip())
    except Exception:
        return False


def evidence(base: Path | None = None, marks_path: Path | None = None) -> dict[str, bool]:
    base = Path(base or BASE)
    marks = _marks(marks_path or base / "first_steps.json")
    from core.user_dirs import folder
    docs = folder("documents") / "Vortis"
    probes = {
        "talk": lambda: (base / "recall.db").exists(),
        "routine": lambda: _routine_made(base),
        "operator": lambda: False,
        "document": lambda: _nonempty(docs, "*.xlsx") or _nonempty(docs, "*.docx"),
        "pomodoro": lambda: (base / "focus_log.json").exists(),
        "away": lambda: False,
        "brief": lambda: _nonempty(base / "briefs", "*.md"),
        "gestures": lambda: (base / "models" / "gesture_recognizer.task").exists(),
        "phone": lambda: (base / "hud_key").exists(),
        "tv": _tv_set,
    }
    out = {}
    for key, _, _ in STEPS:
        try:
            out[key] = key in marks or bool(probes[key]())
        except Exception:
            out[key] = key in marks
    return out


def checklist_markdown(done: dict[str, bool]) -> str:
    lines = ["## What I can do", ""]
    lines += [f"- **{name}**: {what}" for name, what in CAPABILITIES]
    count = sum(done.values())
    lines += ["", f"## First steps ({count}/{len(STEPS)})", ""]
    for key, title, hint in STEPS:
        lines.append(f"- [{'x' if done.get(key) else ' '}] {title}" + ("" if done.get(key) else f": {hint}"))
    return "\n".join(lines)


def next_step(done: dict[str, bool]) -> tuple[str, str] | None:
    for key, title, hint in STEPS:
        if not done.get(key):
            return title, hint
    return None

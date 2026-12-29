"""Morning brief: today's calendar, mail that needs an answer (drafts only),
priorities and one thing worth knowing, shown on screen. It is not read aloud."""
from __future__ import annotations

import re
import shutil
import subprocess
import threading
import time
from datetime import date, datetime, timedelta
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
        "few words that you are preparing it. The brief appears on the screen by "
        "itself when it is ready; never ask whether to show it and do not read it aloud. "
        "Only when the user asks to hear it, use reports with action read."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "language": {"type": "STRING", "description": "The language the user is speaking, e.g. English"},
            "drafts": {"type": "BOOLEAN", "description": "Save reply drafts in Gmail (default true)"},
            "when": {"type": "STRING", "description": (
                "Only when the user names another day or time, exactly as said: 'sutra 07:00', "
                "'tomorrow 7:00', 'prekosutra', '2026-12-15 07:00'. A day in the future makes the "
                "brief for that day; a time makes it run then. Leave empty for now.")},
        },
    },
}

HOME = Path.home() / ".vortis"
PRIORITIES = HOME / "priorities.md"
BRIEFS = HOME / "briefs"
GMAIL = "mcp__claude_ai_Gmail__"
CALENDAR = "mcp__claude_ai_Google_Calendar__"
READ = tuple(GMAIL + t for t in ("search_threads", "get_thread", "get_message", "list_drafts",
                                 "get_draft", "list_labels")) + \
    tuple(CALENDAR + t for t in ("list_calendars", "list_events", "get_event", "search_events"))
BLOCKED = tuple(GMAIL + t for t in ("send_message", "reply", "forward", "update_draft", "delete_draft",
                                   "trash_message", "trash_thread")) + ("Bash", "Write", "Edit", "WebFetch")


DAYS = {"danas": 0, "today": 0, "sutra": 1, "tomorrow": 1, "prekosutra": 2}
CLOCK = re.compile(r"(?<![\d:])([01]?\d|2[0-3])(?:[:.h]([0-5]\d))?\s*(?:h|casova|časova)?(?![\d:])")
ISO = re.compile(r"\d{4}-\d{2}-\d{2}")


def resolve_when(text, now: datetime | None = None) -> tuple[date, datetime | None]:
    moment = now or datetime.now().astimezone()
    raw = str(text or "").strip().lower()
    if not raw:
        return moment.date(), None
    day = None
    found = ISO.search(raw)
    if found:
        try:
            day = date.fromisoformat(found.group())
        except ValueError:
            day = None
        raw = raw.replace(found.group(), " ")
    words = re.findall(r"[a-zšđčćž]+", raw)
    if day is None:
        for word in words:
            if word in DAYS:
                day = moment.date() + timedelta(days=DAYS[word])
                break
    clock = None
    match = CLOCK.search(re.sub(r"[a-zšđčćž]{2,}", " ", raw)) if re.search(r"\d", raw) else None
    if match:
        clock = (int(match.group(1)), int(match.group(2) or 0))
    if clock is None:
        return day or moment.date(), None
    if day is None:
        day = moment.date()
        if moment.replace(hour=clock[0], minute=clock[1], second=0, microsecond=0) <= moment:
            day += timedelta(days=1)
    target = datetime(day.year, day.month, day.day, clock[0], clock[1], tzinfo=moment.tzinfo)
    return day, target


def allowed(drafts: bool) -> tuple:
    return READ + (("WebSearch",) + ((GMAIL + "create_draft",) if drafts else ()))


def _country() -> str:
    try:
        from core import region
        return region.country_name(region.home_country())
    except Exception:
        return ""


def _prompt(language: str, drafts: bool, day: date | None = None, country: str | None = None) -> str:
    today = (day or date.today()).strftime("%A %d %B %Y")
    place = _country() if country is None else country
    priorities = PRIORITIES.read_text(encoding="utf-8").strip() if PRIORITIES.exists() else ""
    mail = ("For each email that clearly needs a reply from the user, save a short reply "
            "as a Gmail DRAFT with create_draft. Never send, reply, forward or delete anything."
            if drafts else "Do not create drafts. Never send, reply, forward or delete anything.")
    parts = [
        f"Prepare the user's morning brief for {today}. Write it in {language}.",
        f"1. Read the events of {today} from Google Calendar (all calendars). Merge exact duplicates.",
        "2. Search Gmail for unread or important threads from the last 24 hours that need the user. "
        + mail,
        f"3. Rank the top three priorities for {today} using the user's profile, the priorities list and "
        "that day's calendar.",
        "4. Find one thing worth knowing today that fits the user's work (one web search at most).",
        (f"5. Search the news in {language} for {place} (one web search, the query is just the word "
         f"'news' in {language}) and list the three main headlines of {today} with their sources."
         if place else
         f"5. Search the news in {language} (one web search) and list the three main headlines of "
         f"{today} with their sources."),
        "Reply with two or three short spoken sentences that give the essence, then a line with "
        "three dashes, then the full brief in Markdown with the headings Schedule, Mail, "
        "Priorities, One thing to know and News. Name each draft you saved. Do not invent events, "
        "mail or headlines.",
    ]
    if profile.load():
        parts.append("User profile:\n" + profile.load())
    if priorities:
        parts.append("Priorities list:\n" + priorities[:3000])
    extras = _extras()
    if extras:
        parts.append("Add a short heading Personal with these facts, as given:\n" + extras)
    sections = _sections(day)
    if sections:
        parts.append("Add each of the following as its own short heading with the facts as given, "
                     "one or two spoken-friendly sentences, nothing invented:\n" + sections)
    return "\n\n".join(parts)


def _extras() -> str:
    lines = []
    for name in ("srs", "shopping", "health"):
        try:
            mod = __import__(f"core.{name}", fromlist=["brief_line"])
            line = mod.brief_line()
        except Exception:
            line = ""
        if line:
            lines.append("- " + line)
    line = _duet_line()
    if line:
        lines.append("- " + line)
    return "\n".join(lines)


def _agenda_section(day: date | None = None) -> str:
    try:
        from core import agenda

        entry = agenda.load(day)
        if entry is None:
            return ""
        lines = []
        for event in entry["events"]:
            start = datetime.fromisoformat(event["start"]).strftime("%H:%M")
            lines.append(f"{start} {event['title']}")
        todo = entry["todoist_due"]
        late = sum(1 for t in todo if t["overdue"])
        if todo:
            lines.append(f"Todoist: {len(todo)} due, {late} overdue")
        return "Agenda: " + ("; ".join(lines) if lines else "nothing scheduled")
    except Exception:
        return ""


def _reply_section() -> str:
    try:
        from core import attention

        now = datetime.now().astimezone()
        items = attention.gather(now)
        if not items:
            return "Needs your reply: nothing"
        top = "; ".join(f"{i['title']} ({attention.age(i['when'], now)})" for i in items[:3])
        return f"Needs your reply: {len(items)} waiting, oldest first: {top}"
    except Exception:
        return ""


def _status_section() -> str:
    try:
        from core import duet_selftest

        return "Integrations: " + duet_selftest.status_line()
    except Exception:
        return ""


def _sections(day: date | None = None) -> str:
    return "\n".join("- " + s for s in (_agenda_section(day), _reply_section(), _status_section()) if s)


def _duet_line() -> str:
    try:
        from core import duet_bridge

        info = duet_bridge.morning_result()
        if info is None:
            return ""
        return "Duet's morning report, information only: " + " ".join(duet_bridge.spoken_text(info, 300).split())
    except Exception:
        return ""


def _claude() -> str | None:
    return shutil.which("claude")


def build(language: str = "English", drafts: bool = True, timeout: float = 420, day: date | None = None) -> str:
    exe = _claude()
    if not exe:
        raise RuntimeError("the claude command is not installed")
    cmd = [exe, "-p", _prompt(language, drafts, day), "--output-format", "text",
           "--allowedTools", *allowed(drafts), "--disallowedTools", *BLOCKED]
    done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, cwd=str(HOME if HOME.exists() else Path.home()))
    text = (done.stdout or "").strip()
    if done.returncode != 0 or not text:
        raise RuntimeError(failure(done.returncode, done.stdout, done.stderr))
    BRIEFS.mkdir(parents=True, exist_ok=True)
    (BRIEFS / f"{(day or date.today()).isoformat()}.md").write_text(text, encoding="utf-8")
    return text


# Notices the claude command prints on stderr that are not the error itself.
# Reporting one of them as the reason hid the real cause (an expired sign-in,
# printed on stdout).
NOISE = ("Denying Bash also turns off the PowerShell tool", "CLAUDE_CODE_USE_POWERSHELL_TOOL")


def failure(code: int, stdout: str, stderr: str) -> str:
    """Why the claude command gave no brief, in words the user can act on."""
    lines = [ln.strip() for ln in ((stderr or "").splitlines() + (stdout or "").splitlines())
             if ln.strip() and not any(n in ln for n in NOISE)]
    msg = " ".join(lines)[-300:]
    if not msg:
        return f"the claude command gave no answer (exit code {code})"
    low = msg.lower()
    if any(k in low for k in ("authenticate", "oauth", "not logged in", "please log in", "/login")):
        return (f"the claude command is signed out ({msg[:160]}). Open a terminal, run claude "
                "and sign in again")
    return msg


def today_path() -> Path:
    return BRIEFS / f"{time.strftime('%Y-%m-%d')}.md"


def _read_mark() -> Path:
    return BRIEFS / f"{time.strftime('%Y-%m-%d')}.read"


def was_read() -> bool:
    """Read today. A mark without today's brief (left by a failed run) does not
    count: the brief still has to be made."""
    return _read_mark().exists() and today_path().exists()


def mark_read() -> None:
    BRIEFS.mkdir(parents=True, exist_ok=True)
    _read_mark().touch()


def split(text: str) -> tuple:
    spoken, _, detail = text.partition("\n---")
    return spoken.strip() or detail.strip()[:1500], detail.strip() or text


def shown_instruction(language: str) -> str:
    return (f"The morning brief is on the user's screen. Say only that, in {language or 'English'}, in a "
            "few words. Do not read it, summarize it or ask anything.")


def on_screen(text: str) -> str:
    """The whole brief for the screen: the essence first, then the details."""
    spoken, detail = split(text)
    return detail if spoken in detail else f"{spoken}\n\n{detail}"


def read_instruction(language: str, spoken: str) -> str:
    return ("The morning brief is ready and is on the screen. The user asked to hear it: read it now, in "
            f"{language or 'English'}, word for word and all the way to the end: " + spoken)


def _say(player, instruction: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(instruction)


_READ = threading.Event()


def _work(language: str, drafts: bool, day: date | None, player) -> None:
    lang = language or "English"
    text = build(lang, drafts) if day is None else build(lang, drafts, day=day)
    if player:
        try:
            player.show_content("Morning brief", on_screen(text))
        except Exception as e:
            _say(player, f"The morning brief is saved but could not be shown ({e}). Tell the user that in {lang}, "
                         "in one short sentence.")
            return
    _say(player, read_instruction(lang, split(text)[0]) if _READ.is_set() else shown_instruction(lang))
    if day is None or day == date.today():
        mark_read()


def start(language: str, drafts: bool, player, day: date | None = None, read: bool = False):
    from core import lifecycle

    lang = language or "English"
    if read:
        _READ.set()
    for job in lifecycle.registry().running():
        if job.title == "Morning brief":
            return job                       # already being prepared: one at a time
    if not read:
        _READ.clear()
    return lifecycle.spawn(
        "Morning brief", _work, lang, drafts, day, player=player, name="morning-brief",
        on_error=lambda e: f"The morning brief could not be prepared ({e}). Tell the user briefly in {lang}.")


def schedule(target: datetime, language: str, drafts: bool, player) -> str:
    day = target.date()
    try:
        from core.routines import desktop

        eng = desktop.engine()
    except Exception:
        eng = None
    if eng is not None:
        text = (f"Call morning_brief now with language '{language}', drafts {str(drafts).lower()} and "
                f"when '{day.isoformat()}', and say nothing else. It shows itself on the screen; do not read it aloud.")
        eng.add(name=f"Morning brief {target:%Y-%m-%d %H:%M}", kind="prompt", text=text,
                trigger={"type": "time", "rule": {"type": "once", "at_ts": target.timestamp()}})
        return "routine"
    delay = max(0.0, (target - datetime.now(target.tzinfo)).total_seconds())
    timer = threading.Timer(delay, start, args=(language, drafts, player, day))
    timer.daemon = True
    timer.start()
    return "timer"


def run(parameters: dict, player=None, session_memory=None) -> str:
    language = str(parameters.get("language") or "English").strip()
    drafts = parameters.get("drafts")
    drafts = True if drafts is None else bool(drafts)
    now = datetime.now().astimezone()
    day, target = resolve_when(parameters.get("when"), now)
    if target is not None and target > now + timedelta(minutes=1):
        how = schedule(target, language, drafts, player)
        return (f"Scheduled ({how}): the morning brief for {day.isoformat()} will be prepared at "
                f"{target:%Y-%m-%d %H:%M}, not now. Tell the user in a few words that it is set for "
                f"{target:%H:%M} on {day.isoformat()}.")
    if player:
        try:
            player.write_log("SYS: preparing the morning brief")
        except Exception:
            pass
    job = start(language, drafts, player, None if day == now.date() else day)
    return (f"Started as task {job.id}. The brief is being prepared in the background and will be "
            "shown on the screen by itself when it is ready. Tell the user in a few "
            "words that you are preparing it.")

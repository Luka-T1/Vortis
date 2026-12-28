"""The evening report: what the day held and what is waiting tomorrow.

Built on this PC from what Vortis already keeps, without any model. The short text, which may be read aloud, carries only
counts, project names and calendar titles; who wrote and the health numbers stay on the card."""
from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

TITLE = "Večernji izveštaj"
MAX_PROJECTS = 6
_FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def plural(n: int, one: str, few: str, many: str) -> str:
    """Serbian counting: 1 poruka, 2 poruke, 5 poruka, 11 poruka, 21 poruka."""
    if n % 10 == 1 and n % 100 != 11:
        word = one
    elif n % 10 in (2, 3, 4) and n % 100 not in (12, 13, 14):
        word = few
    else:
        word = many
    return f"{n} {word}"


def duration(minutes: int) -> str:
    h, m = divmod(int(minutes), 60)
    return " ".join(x for x in (f"{h} h" if h else "", f"{m} min" if m or not h else "") if x)


def commits(since: datetime, folders: list[Path] | None = None) -> list[tuple[str, int]]:
    if folders is None:
        from core import projects

        folders = [Path(__file__).resolve().parent.parent] + [Path(p) for p in projects.recent()]
    out, seen = [], set()
    for folder in folders:
        key = str(folder).casefold()
        if key in seen or not (folder / ".git").exists():
            continue
        seen.add(key)
        if len(seen) > MAX_PROJECTS:
            break
        done = subprocess.run(["git", "-C", str(folder), "log", "--no-merges", "--format=%h",
                               f"--since={since.isoformat()}"], capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=8, creationflags=_FLAGS)
        if done.returncode == 0 and done.stdout.split():
            out.append((folder.name, len(done.stdout.split())))
    return out


def _agenda(day) -> dict | None:
    from core import agenda

    entry = agenda.load(day)
    if entry is None:
        return None
    events = []
    for e in entry["events"]:
        start = datetime.fromisoformat(e["start"]).astimezone()
        end = datetime.fromisoformat(e["end"]).astimezone() if e.get("end") else start
        events.append({"title": e["title"], "start": start, "end": end})
    return {"events": events, "todo": entry["todoist_due"]}


def _modes(now: datetime) -> dict:
    from core import modes

    return modes.minutes_on(now.date(), now.timestamp())


def _pomodoros(now: datetime) -> int:
    from core import focus

    if not focus.LOG.exists():
        return 0
    return int(json.loads(focus.LOG.read_text(encoding="utf-8")).get(now.date().isoformat(), 0))


def _cards(now: datetime) -> dict:
    from core import srs

    today = now.date()
    return {"done": sum(1 for c in srs._load(srs.PATH) if c.get("last") == today.isoformat()),
            "left": len(srs.due(today, path=srs.PATH)),
            "tomorrow": len(srs.due(today + timedelta(days=1), path=srs.PATH))}


def _tasks(since: datetime) -> dict:
    from core.tasks import desktop

    eng = desktop.engine()
    rows = [t for t in (eng.store.all() if eng else [])
            if float(t.get("finished") or 0) >= since.timestamp()]
    return {s: [str(t.get("title") or "") for t in rows if t.get("status") == s] for s in ("done", "failed")}


def _messages(now: datetime) -> list[str]:
    from core import attention

    return [i["title"] for i in attention.gather(now, github=[]) if i["source"] == "poruka"]


def _health() -> dict | None:
    from core import health

    s = health.summary(path=health.PATH)
    return s if s["water"] or s["kcal"] else None


def collect(now: datetime | None = None) -> dict:
    now = now or datetime.now().astimezone()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    parts = {
        "modes": lambda: _modes(now), "pomodoros": lambda: _pomodoros(now),
        "today": lambda: _agenda(now.date()), "tomorrow": lambda: _agenda(now.date() + timedelta(days=1)),
        "commits": lambda: commits(midnight), "cards": lambda: _cards(now),
        "tasks": lambda: _tasks(midnight), "messages": lambda: _messages(now), "health": _health,
    }
    out: dict = {"now": now, "missing": []}
    for key, fn in parts.items():
        try:
            out[key] = fn()
        except Exception as e:
            print(f"[Evening] {key}: {type(e).__name__}: {e}")
            out[key] = None
            out["missing"].append(key)
    return out


def _mode_text(minutes: dict) -> str:
    from core import modes

    return ", ".join(f"{modes.MODES[k].name} {duration(v)}"
                     for k, v in sorted(minutes.items(), key=lambda x: -x[1]))


def _clock(event: dict) -> str:
    return event["start"].strftime("%H:%M")


def spoken(d: dict) -> str:
    did = []
    if d["modes"]:
        did.append(_mode_text(d["modes"]))
    if d["pomodoros"]:
        did.append(plural(d["pomodoros"], "pomodoro", "pomodora", "pomodora"))
    past = [e for e in (d["today"] or {}).get("events", []) if e["end"] <= d["now"]]
    if past:
        did.append(plural(len(past), "događaj", "događaja", "događaja") + " iz kalendara")
    if d["commits"]:
        did.append("izmene u kodu: " + ", ".join(f"{name} {n}" for name, n in d["commits"]))
    if (d["cards"] or {}).get("done"):
        did.append("ponovljeno " + plural(d["cards"]["done"], "kartica", "kartice", "kartica"))
    if (d["tasks"] or {}).get("done"):
        n = len(d["tasks"]["done"])
        did.append(plural(n, "završen pozadinski zadatak", "završena pozadinska zadatka",
                          "završenih pozadinskih zadataka"))
    out = ["Ser, danas: " + "; ".join(did) + "." if did else "Ser, za danas nemam ništa zabeleženo."]
    waiting = []
    if d["messages"]:
        waiting.append(plural(len(d["messages"]), "poruka", "poruke", "poruka") + " bez odgovora")
    if (d["cards"] or {}).get("left"):
        waiting.append(plural(d["cards"]["left"], "kartica", "kartice", "kartica") + " za ponavljanje")
    if (d["tasks"] or {}).get("failed"):
        n = len(d["tasks"]["failed"])
        waiting.append(plural(n, "neuspeo pozadinski zadatak", "neuspela pozadinska zadatka",
                              "neuspelih pozadinskih zadataka"))
    if waiting:
        out.append("Čeka: " + ", ".join(waiting) + ".")
    if d["tomorrow"] is None:
        out.append("Raspored za sutra još nemam.")
    elif d["tomorrow"]["events"]:
        events = d["tomorrow"]["events"]
        out.append(f"Sutra: {plural(len(events), 'događaj', 'događaja', 'događaja')}, prvi u "
                   f"{_clock(events[0])}, {events[0]['title']}.")
    else:
        out.append("Sutra je kalendar prazan.")
    return " ".join(out)


NAMES = {"modes": "režimi", "pomodoros": "pomodoro", "today": "današnji raspored",
         "tomorrow": "sutrašnji raspored", "commits": "izmene u kodu", "cards": "kartice",
         "tasks": "pozadinski zadaci", "messages": "poruke", "health": "zdravlje"}


def markdown(d: dict) -> str:
    out = []

    def section(name: str, rows: list[str]) -> None:
        if rows:
            out.append(f"## {name}\n" + "\n".join(f"- {r}" for r in rows))

    rows = [_mode_text(d["modes"]).capitalize()] if d["modes"] else []
    if d["pomodoros"]:
        rows.append(plural(d["pomodoros"], "pomodoro", "pomodora", "pomodora"))
    section("Vreme", rows)
    today = d["today"] or {"events": [], "todo": []}
    section("Kalendar danas", [f"{_clock(e)} {e['title']}" for e in today["events"]])
    if today["todo"]:
        late = sum(1 for t in today["todo"] if t["overdue"])
        section("Todoist", [f"Na poslednjem spisku: {len(today['todo'])} za danas, od toga kasni {late}. "
                            "Šta je u međuvremenu završeno, Vortis ne vidi."])
    section("Kod", [f"{name}: {plural(n, 'commit', 'commita', 'commita')}" for name, n in d["commits"] or []])
    cards = d["cards"] or {"done": 0, "left": 0, "tomorrow": 0}
    if any(cards.values()):
        section("Kartice", [f"Ponovljeno {cards['done']}, ostalo {cards['left']}, za sutra ukupno {cards['tomorrow']}"])
    tasks = d["tasks"] or {"done": [], "failed": []}
    section("Pozadinski zadaci", tasks["done"] + [f"Nije uspelo: {t}" for t in tasks["failed"]])
    section("Čeka tvoj odgovor", list(d["messages"] or []))
    if d["health"]:
        h = d["health"]
        section("Zdravlje", [f"Voda {h['water']} od {h['water_goal']} ml", f"{h['kcal']} od {h['kcal_goal']} kcal"])
    if d["tomorrow"] is None:
        section("Sutra", ["Raspored još nije stigao"])
    else:
        section("Sutra", [f"{_clock(e)} {e['title']}" for e in d["tomorrow"]["events"]] or ["Kalendar je prazan"])
    if d["missing"]:
        section("Nije pročitano", [NAMES[k] for k in d["missing"]])
    return "\n\n".join(out)

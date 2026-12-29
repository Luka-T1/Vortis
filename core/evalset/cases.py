"""Eval set: schedule, tasks and files. Runs only inside the sandbox made by scripts/eval_vortis.py."""
from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path


def _at(offset: int, clock: str) -> str:
    day = datetime.now().astimezone() + timedelta(days=offset)
    hour, minute = map(int, clock.split(":"))
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0).isoformat()


def seed() -> Path:
    from core import agenda

    for offset, events, todo in (
        (0, [("Predavanje iz baza", "00:00")], [("Predati izveštaj", True), ("Kupiti toner", False)]),
        (1, [("Kolokvijum", "09:00"), ("Sastanak tima", "17:30")], []),
        (2, [], []),
    ):
        day = (datetime.now() + timedelta(days=offset)).date().isoformat()
        agenda.store({"date": day, "events": [{"title": t, "start": _at(offset, c)} for t, c in events],
                      "todoist_due": [{"title": t, "due": day, "overdue": o} for t, o in todo]})
    root = Path.home() / "eval"
    (root / "docs").mkdir(parents=True, exist_ok=True)
    (root / "docs" / "beleske.txt").write_text("opruge 45 N/mm", encoding="utf-8")
    (root / "docs" / "plan.md").write_text("# plan", encoding="utf-8")
    return root


def ask(text: str) -> str:
    from core.basics import answers
    from core.basics.match import match

    hit = match(text)
    return (answers.answer(hit) or "") if hit else ""


def cases(root: Path) -> list[tuple[str, str, object, object]]:
    """(group, name, run, check): run() returns a value, check(value) says whether it is right."""
    from actions.file_controller import file_controller
    from core import routine_parse
    from core.tasks.store import TaskStore, new_id

    docs = str(root / "docs")
    now = datetime(2026, 1, 7, 10, 0).astimezone()
    store = TaskStore(root / "tasks")
    tid = new_id()

    def has(*parts):
        return lambda out: all(p.lower() in str(out).lower() for p in parts)

    def when(**want):
        return lambda out: all(out.get(k) == v for k, v in want.items())

    def said(text, *parts):
        return ("raspored", text, lambda: ask(text), has(*parts))

    def parsed(text, **want):
        return ("zadaci", text, lambda: routine_parse.parse(text, now), when(**want))

    def file(label, check, **params):
        return ("fajlovi", label, lambda: file_controller(params), check)

    def reread():
        return TaskStore(root / "tasks").get(tid) or {}

    return [
        said("šta imam danas na agendi", "Predavanje iz baza", "ceo dan"),
        said("sta imam danas", "Predati izveštaj", "kasni"),
        said("šta imam sutra", "Kolokvijum", "09:00", "Sastanak tima"),
        said("imam li nešto zakazano sutra", "17:30"),
        said("šta imam prekosutra", "nemate zakazanih"),
        said("kad mi je sledeći događaj", "Kolokvijum"),
        said("koji mi je sledeći termin", "Kolokvijum"),
        said("koji dan je sutra", "sutra"),
        parsed("remind me to call mom tomorrow at 9:00", kind="say", at="2026-01-08 09:00"),
        parsed("check the news every day at 8:00", time="08:00"),
        parsed("stretch every 45 minutes", every_minutes=45),
        parsed("drink water in 20 minutes", at="2026-01-07 10:20"),
        parsed("show the report on startup", on="startup"),
        parsed("back up the project every weekday at 18:00", time="18:00", days=[1, 2, 3, 4, 5]),
        parsed("write something nice", when=False),
        ("zadaci", "create a task", lambda: store.create({"id": tid, "title": "Eval", "status": "queued", "created": 1}),
         has("queued")),
        ("zadaci", "finish it and read it after a restart",
         lambda: (store.update(tid, status="done"), reread())[1], when(status="done", title="Eval")),
        file("list a folder", has("beleske.txt", "plan.md"), action="list", path=docs),
        file("read a file", has("45 N/mm"), action="read", path=docs, name="beleske.txt"),
        file("missing file", has("not found"), action="read", path=docs, name="nema.txt"),
        file("create a file", has("File created"), action="create_file", path=docs, name="novo.txt", content="a"),
        file("append to it", has("Appended"), action="write", path=docs, name="novo.txt", content="b", append=True),
        file("rename it", has("Renamed"), action="rename", path=docs, name="novo.txt", new_name="staro.txt"),
        file("find by name", has("staro.txt"), action="find", path=str(root), name="staro"),
        file("refuse outside the home folder", has("Access denied"), action="list", path=str(Path(root.anchor))),
        file("refuse to delete the home folder", has("Protected"), action="delete", path=str(Path.home())),
    ]

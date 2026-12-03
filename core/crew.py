from __future__ import annotations

import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field
from typing import Callable

from core import models, specialists

MAX_STEPS = 6
PARALLEL = 3
ROUNDS = 2
CONTEXT_CHARS = 6000


def _lang() -> str:
    from core import session_rules

    return session_rules.lang_line()


LEAD = (
    "You lead a team of specialist agents inside Vortis, a voice assistant for an engineer. Split the "
    "user's goal into at most {n} steps and give each step to the one specialist that fits it best. A step "
    "may build on earlier steps: list their ids in needs. Steps without needs run at the same time, so keep "
    "independent work independent and do not split work that one specialist can do in one go. Rate each "
    "step easy (lookup, routine), normal, or hard (design, proof, safety, unclear requirements). Do not do "
    "the work yourself. Reply with JSON only:\n"
    "{{\"summary\": \"the plan in one sentence\", \"steps\": [{{\"id\": \"s1\", \"specialist\": \"<name>\", "
    "\"task\": \"exact instructions with every number the user gave\", \"needs\": [], "
    "\"difficulty\": \"easy|normal|hard\"}}]}}\n\nSpecialists:\n{roster}"
)
REVIEW = (
    "You review a team's work for the user's goal. Check every step against the goal: wrong or unchecked "
    "numbers, missing units, contradictions between steps, parts of the goal nobody answered. Approve when "
    "the work answers the goal, even if it could be polished. Reply with JSON only: "
    "{\"approved\": true or false, \"issues\": [{\"step\": \"<id>\", \"problem\": \"what is wrong and what to fix\"}]}"
)
FINAL = (
    "You lead a team of specialists and write the team's final answer to the user's goal from their results. "
    "Start with one or two short spoken sentences with the answer, then a line with three dashes, then "
    "Markdown with: the answer, the key numbers with units, where specialists disagreed and which view holds, "
    "open questions, and a short section per step. Keep every chart block a specialist produced. Do not "
    "invent numbers no specialist computed. Reply in English."
)


class Cancelled(RuntimeError):
    pass


@dataclass
class Step:
    id: str
    specialist: str
    task: str
    needs: list[str] = field(default_factory=list)
    difficulty: str = models.NORMAL
    status: str = "waiting"
    answer: str = ""
    rung: str = ""
    error: str = ""
    rounds: int = 0
    seconds: float = 0.0


class Crew:
    def __init__(self, desk: specialists.Desk | None = None, cascade: models.Cascade | None = None,
                 log: Callable[[str], None] = print, on_update: Callable[[list[dict]], None] | None = None,
                 max_steps: int = MAX_STEPS, parallel: int = PARALLEL, rounds: int = ROUNDS):
        self.desk = desk or specialists.desk()
        self.cascade = cascade or models.Cascade(log=log, label="crew")
        self.log = log
        self.on_update = on_update
        self.max_steps = max_steps
        self.parallel = parallel
        self.rounds = max(1, rounds)
        self._lock = threading.Lock()

    def roster(self, names: list[str] | None = None) -> dict:
        roster = self.desk.roster
        picked = {n: roster[n] for n in (names or []) if n in roster}
        return picked or roster

    def plan(self, goal: str, names: list[str] | None = None) -> tuple[str, list[Step]]:
        roster = self.roster(names)
        if not roster:
            raise ValueError("no specialists are installed")
        listing = "\n".join(f"- {s.name}: {s.title}. {s.description}" for s in roster.values())
        summary, raw = "", []
        try:
            text = self.cascade.text(LEAD.format(n=self.max_steps, roster=listing), goal,
                                     level=models.grade(goal), job="crew lead")
            data = models.parse_json(text)
            if isinstance(data, dict):
                summary, raw = str(data.get("summary") or ""), data.get("steps") or []
        except Exception as e:
            self.log(f"[Crew] the lead could not plan: {str(e)[:160]}")
        steps = self.clean(raw, roster, goal)
        if not steps:
            name = (specialists.pick(goal, roster, 1) or list(roster)[:1])[0]
            steps = [Step("s1", name, goal, difficulty=models.grade(goal))]
            summary = summary or f"{roster[name].title} handles the whole goal."
        return summary, steps

    def clean(self, raw, roster: dict, goal: str) -> list[Step]:
        steps: list[Step] = []
        ids: set[str] = set()
        for i, item in enumerate(raw if isinstance(raw, list) else []):
            if len(steps) >= self.max_steps:
                break
            if not isinstance(item, dict):
                continue
            task = str(item.get("task") or "").strip()
            if not task:
                continue
            sid = str(item.get("id") or "").strip()[:16] or f"s{i + 1}"
            if sid in ids:
                sid = f"s{i + 1}x"
            name = specialists.resolve(str(item.get("specialist") or ""), roster)
            if not name:
                name = (specialists.pick(task, roster, 1) or specialists.pick(goal, roster, 1) or [""])[0]
            if not name:
                continue
            needs = item.get("needs") if isinstance(item.get("needs"), list) else []
            needs = [str(n) for n in dict.fromkeys(str(n) for n in needs) if str(n) in ids]
            level = str(item.get("difficulty") or "").lower()
            steps.append(Step(sid, name, task, needs, level if level in models.GRADES else models.NORMAL))
            ids.add(sid)
        return steps

    def run(self, goal: str, names: list[str] | None = None, cancel: threading.Event | None = None) -> dict:
        began = time.monotonic()
        summary, steps = self.plan(goal, names)
        self.log(f"[Crew] plan: {summary or len(steps)} ({', '.join(f'{s.id} {s.specialist}' for s in steps)})")
        self.emit(steps)
        notes: dict[str, str] = {}
        rounds = 0
        for rounds in range(1, self.rounds + 1):
            todo = [s for s in steps if s.status != "done" or s.id in notes]
            self.execute(goal, steps, todo, notes, cancel)
            if rounds == self.rounds:
                break
            notes = self.review(goal, steps)
            if not notes:
                break
            self.log(f"[Crew] sent back: {', '.join(notes)}")
        if cancel is not None and cancel.is_set():
            raise Cancelled("the team run was cancelled")
        text = self.synthesize(goal, summary, steps)
        return {"text": text, "summary": summary, "rounds": rounds,
                "seconds": round(time.monotonic() - began, 1), "steps": [asdict(s) for s in steps]}

    def execute(self, goal: str, steps: list[Step], todo: list[Step], notes: dict[str, str],
                cancel: threading.Event | None) -> None:
        by_id = {s.id: s for s in steps}
        pending = [s.id for s in todo]
        for sid in pending:
            by_id[sid].status = "waiting"
        running: dict = {}
        with ThreadPoolExecutor(max_workers=max(1, self.parallel), thread_name_prefix="crew") as pool:
            while pending or running:
                if cancel is not None and cancel.is_set():
                    for sid in pending:
                        by_id[sid].status = "cancelled"
                    pending = []
                if pending:
                    dead = [sid for sid in pending
                            if any(by_id[n].status in ("failed", "cancelled") for n in by_id[sid].needs)]
                    for sid in dead:
                        by_id[sid].status, by_id[sid].error = "failed", "a step it builds on failed"
                    ready = [sid for sid in pending if sid not in dead
                             and all(by_id[n].status == "done" for n in by_id[sid].needs)]
                    pending = [sid for sid in pending if sid not in dead and sid not in ready]
                    for sid in ready:
                        running[pool.submit(self.one, goal, by_id[sid], by_id, notes.get(sid, ""))] = sid
                    if dead:
                        self.emit(steps)
                if not running:
                    for sid in pending:
                        by_id[sid].status, by_id[sid].error = "failed", "its inputs never finished"
                    break
                done, _ = wait(list(running), timeout=1.0, return_when=FIRST_COMPLETED)
                for f in done:
                    running.pop(f, None)

    def one(self, goal: str, step: Step, by_id: dict, note: str) -> None:
        step.status = "running"
        self.emit(list(by_id.values()))
        context = "\n\n".join(
            f"Result of step {n} ({self.desk.roster[by_id[n].specialist].title}):\n{by_id[n].answer[:CONTEXT_CHARS]}"
            for n in step.needs)
        prompt = f"Team goal: {goal}\n\nYour step: {step.task}"
        if context:
            prompt += f"\n\nResults you build on:\n\n{context}"
        if note:
            prompt += (f"\n\nThe reviewer sent your step back: {note}\n\nYour previous answer:\n"
                       f"{step.answer[:CONTEXT_CHARS]}\n\nFix what the reviewer found and answer the step again.")
        level = models.HARD if note else step.difficulty
        skip = (step.rung,) if note and step.rung and step.rung != "claude" else ()
        began = time.monotonic()
        models.note_rung("")
        try:
            text, _ = self.desk.ask(step.specialist, prompt, keep=False, log=self.log, level=level, skip=skip)
            step.answer, step.status, step.error = text, "done", ""
            step.rung = models.last_rung() or step.rung
        except Exception as e:
            step.status, step.error = "failed", str(e)[:300]
            self.log(f"[Crew] {step.id} {step.specialist} failed: {step.error[:160]}")
        step.rounds += 1
        step.seconds = round(step.seconds + time.monotonic() - began, 1)
        self.emit(list(by_id.values()))

    def review(self, goal: str, steps: list[Step]) -> dict[str, str]:
        notes = {s.id: f"the step failed: {s.error}" for s in steps if s.status == "failed"
                 and s.error != "a step it builds on failed"}
        done = [s for s in steps if s.status == "done"]
        if not done:
            return notes
        body = "\n\n".join(f"## Step {s.id}: {s.task}\n{s.answer[:CONTEXT_CHARS]}" for s in done)
        try:
            text = self.cascade.text(REVIEW, f"Goal: {goal}\n\n{body}", level=models.NORMAL, job="crew review")
        except Exception as e:
            self.log(f"[Crew] review skipped: {str(e)[:160]}")
            return notes
        data = models.parse_json(text)
        if not isinstance(data, dict) or data.get("approved") is True:
            return notes
        ids = {s.id for s in done}
        for issue in data.get("issues") or []:
            if isinstance(issue, dict) and str(issue.get("step")) in ids and issue.get("problem"):
                notes[str(issue["step"])] = str(issue["problem"])[:800]
        return notes

    def synthesize(self, goal: str, summary: str, steps: list[Step]) -> str:
        parts = []
        for s in steps:
            title = self.desk.roster[s.specialist].title
            body = s.answer if s.status == "done" else f"(no result: {s.error or s.status})"
            parts.append(f"### {s.id} · {title}\nTask: {s.task}\n\n{body[:CONTEXT_CHARS]}")
        merged = "\n\n".join(parts)
        if len([s for s in steps if s.status == "done"]) == 1 and len(steps) == 1:
            return steps[0].answer
        try:
            return self.cascade.text(FINAL + (" " + _lang() if _lang() else ""), f"Goal: {goal}\nPlan: {summary}\n\nTeam results:\n\n{merged}",
                                     level=models.grade(goal), job="crew answer", timeout=300)
        except Exception as e:
            self.log(f"[Crew] the final answer could not be written: {str(e)[:160]}")
            return "The team finished; the combined answer could not be written.\n---\n" + merged

    def emit(self, steps: list[Step]) -> None:
        if not self.on_update:
            return
        with self._lock:
            snap = [{"id": s.id, "specialist": s.specialist, "status": s.status, "rung": s.rung,
                     "difficulty": s.difficulty} for s in steps]
        try:
            self.on_update(snap)
        except Exception:
            pass

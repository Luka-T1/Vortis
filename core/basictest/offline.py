from __future__ import annotations

import time
from datetime import datetime

from core import dryrun
from core.basictest import truth
from core.basictest.checks import Judge, Seen
from core.basictest.questions import QUESTIONS
from core.basictest.runner import save, verdict

MODE = "bez modela"


def run(questions=QUESTIONS) -> dict:
    from core.basics import answers, service
    from core.basics.match import ACT, match

    started = datetime.now()
    meter = truth.Meter().start()
    judge = Judge(meter)
    rows, left = [], []
    dryrun.start()
    try:
        time.sleep(2.0)
        for question in questions:
            hit = match(question.text)
            if hit is None:
                left.append(question.key)
                continue
            judge.prepare(question)
            dryrun.take()
            errors, text = [], ""
            began, start = datetime.now(), time.monotonic()
            try:
                if hit.kind == ACT:
                    name, args = answers.tool_call(hit)
                    if not dryrun.blocks(name, args):
                        raise RuntimeError(f"{name} is not stopped by the dry run")
                    text = service.acted(hit, dryrun.NOTE)
                else:
                    text = answers.answer(hit) or ""
            except Exception as e:
                errors.append(f"{type(e).__name__}: {e}")
            took = time.monotonic() - start
            calls = dryrun.take()
            seen = Seen(text, [c for c in calls if not c["executed"]], [c for c in calls if c["executed"]], began, datetime.now())
            rows.append(verdict(question, seen, judge, errors, True, took if text else None, took if text else None, service.LOCAL))
    finally:
        dryrun.stop()
        meter.stop()
    note = f"Preskočeno je {len(left)} pitanja koja traže model: {', '.join(left)}." if left else ""
    return save(rows, MODE, started, note)

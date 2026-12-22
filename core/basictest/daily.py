from __future__ import annotations

import json
import time

from core.basictest import offline, runner

WAIT_S = 1500.0
COMMAND = "testiraj-osnovno"


def _reports() -> set:
    return set(runner.REPORTS.glob("osnovno-2*.json")) if runner.REPORTS.exists() else set()


def live(signal=None, wait: float = WAIT_S, step: float = 2.0) -> tuple[bool, dict | None]:
    from core import instance

    before = _reports()
    if not (signal or instance.signal_running)(COMMAND):
        return False, None
    end = time.monotonic() + wait
    while time.monotonic() < end:
        fresh = _reports() - before
        if fresh:
            path = max(fresh)
            return True, {**json.loads(path.read_text(encoding="utf-8")), "path": str(path)}
        time.sleep(step)
    return True, None


def _line(row: dict) -> str:
    # "why" and "excerpt" can hold private text, so only the fixed outage reason and the source leave the machine
    notes = [row["down"]] if row.get("down") else []
    if row.get("source"):
        notes.append(f"izvor: {row['source']}")
    return f"- {row['key']}: {row['verdict']}" + (f" ({'; '.join(notes)})" if notes else "")


def run(report=None, signal=None, wait: float = WAIT_S, local=offline.run) -> tuple[bool, str]:
    running, result = live(signal, wait)
    if result is not None:
        how = "Vortis je bio pokrenut, pitanja su prošla kroz njega."
    else:
        how = ("Vortis je bio pokrenut, ali nije završio test, pa je proveren samo deo bez modela." if running
               else "Vortis nije bio pokrenut, pa je proveren samo deo bez modela.")
        result = local()
    bad = [r for r in result["rows"] if not r["ok"] and (not r.get("answer_right") or r.get("heavy"))]
    text = f"{how} {result['sentence']}"
    if bad:
        if report is None:
            from core.duet_bridge import send_to_duet as report
        report("bug_report", "Pad testova: osnovna pitanja",
               text + "\n\n" + "\n".join(_line(r) for r in bad[:30]), "high")
    return not bad, text

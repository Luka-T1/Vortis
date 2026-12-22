from __future__ import annotations

import json
import os
import re
import statistics
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

from core import dryrun
from core.basics import plain
from core.basictest import truth
from core.basictest.checks import MODEL_ERROR, Judge, Seen
from core.basictest.questions import ACT, QUESTIONS

REPORTS = Path.home() / ".vortis" / "tests"
COMMAND = "testiraj-osnovno"
CAP_S = 30.0
QUIET_S = 2.2
PACE_S = 1.5
SETTLE_S = 20.0
EXCERPT = 160
PRIVATE_EXCERPT = 60
SKIP = ("SYS:", "ERR:", "DBG:", "NET:", "You:", "Ti:", "FILE:", "FOLDER:")
HEAVY = {"operate", "deep_think", "dev_agent", "team", "computer_control", "browser_control", "dev_assist", "specialist"}

_busy = threading.Lock()


class _MuteQueue:
    def __init__(self, inner):
        self._inner = inner

    def put_nowait(self, _item) -> None:
        return None

    def __getattr__(self, name):
        return getattr(self._inner, name)


class Probe:
    def __init__(self, name: str, jarvis=None):
        self.name = name
        self.jarvis = jarvis
        self.lock = threading.Lock()
        self.reset()

    def reset(self) -> None:
        with self.lock:
            self.lines: list[tuple[float, str]] = []
            self.errors: list[str] = []
            self.source = ""
            self.running = 0
            self.touched = time.monotonic()

    def log(self, text: str) -> None:
        text = str(text or "").strip()
        now = time.monotonic()
        with self.lock:
            if text.startswith("ERR:") or (text.startswith("SYS:") and MODEL_ERROR.search(text)):
                self.errors.append(text[:160])
                self.touched = now
            if not text or text.startswith(SKIP):
                return
            head, sep, body = text.partition(": ")
            if sep and head.strip().lower() in (self.name.strip().lower(), "jarvis", "vortis"):
                self.lines.append((now, body.strip()))
                self.source = str(getattr(self.jarvis, "_answer_source", "") or "")
                self.touched = now

    def tool(self, step: int) -> None:
        with self.lock:
            self.running += step
            self.touched = time.monotonic()


class Session:
    def __init__(self, jarvis):
        self.jarvis = jarvis
        self.module = sys.modules[type(jarvis).__module__]
        self.probe = Probe(getattr(jarvis, "_asst_name", "") or "Vortis", jarvis)
        self._undo: list = []

    def _swap(self, owner, name: str, value) -> None:
        had = name in vars(owner)
        old = vars(owner).get(name)
        self._undo.append((owner, name, had, old))
        setattr(owner, name, value)

    def __enter__(self) -> "Session":
        jarvis, probe, module = self.jarvis, self.probe, self.module
        ui = jarvis.ui
        write = ui.write_log

        def write_log(text):
            probe.log(text)
            return write(text)

        real = jarvis._run_tool_call

        async def run_tool(fc):
            args = dict(fc.args or {})
            probe.tool(1)
            try:
                if dryrun.blocks(fc.name, args):
                    return module.types.FunctionResponse(id=fc.id, name=fc.name, response={"result": dryrun.NOTE})
                return await real(fc)
            finally:
                probe.tool(-1)

        dryrun.start()
        self._swap(ui, "write_log", write_log)
        self._swap(jarvis, "_run_tool_call", run_tool)
        self._swap(jarvis, "_test_running", True)
        self._swap(module, "_recall_add", lambda *a, **k: None)
        self._log_len = len(jarvis._session_log)
        self._was_muted = bool(ui.muted)
        ui.set_muted(True, "(proba)")
        return self

    def __exit__(self, *exc) -> None:
        for owner, name, had, old in reversed(self._undo):
            if had:
                setattr(owner, name, old)
            else:
                delattr(owner, name)
        dryrun.stop()
        del self.jarvis._session_log[self._log_len:]
        if not self._was_muted:
            self.jarvis.ui.set_muted(False, "(proba)")

    def hush(self) -> None:
        queue = self.jarvis.audio_in_queue
        if queue is not None and not isinstance(queue, _MuteQueue):
            self.jarvis.audio_in_queue = _MuteQueue(queue)

    def last_activity(self) -> float:
        return max(self.probe.touched, float(getattr(self.jarvis, "_last_reply_at", 0.0) or 0.0))

    def settle(self, quiet: float, limit: float) -> bool:
        end = time.monotonic() + limit
        while time.monotonic() < end:
            if not self.probe.running and time.monotonic() - self.last_activity() >= quiet:
                return True
            time.sleep(0.1)
        return False

    def ask(self, question, judge: Judge) -> dict:
        self.hush()
        judge.prepare(question)
        dryrun.take()
        self.probe.reset()
        began = datetime.now()
        start = time.monotonic()
        self.jarvis._on_text_command(question.text)
        done = False
        while time.monotonic() - start < CAP_S:
            time.sleep(0.02)
            self.hush()
            with self.probe.lock:
                lines, running = list(self.probe.lines), self.probe.running
            if lines and not running:
                if self.probe.source or time.monotonic() - self.last_activity() >= QUIET_S:
                    done = True
                    break
        with self.probe.lock:
            lines, errors = list(self.probe.lines), list(self.probe.errors)
        calls = dryrun.take()
        text = " ".join(t for _, t in lines)
        seen = Seen(text, [c for c in calls if not c["executed"]], [c for c in calls if c["executed"]], began, datetime.now())
        full = lines[-1][0] - start if lines else None
        reply = float(getattr(self.jarvis, "_last_reply_at", 0.0) or 0.0)
        first = min([x for x in (lines[0][0] if lines else None, reply if reply > start else None) if x], default=None)
        return verdict(question, seen, judge, errors, done, full, first - start if first else None, self.probe.source)


def verdict(question, seen: Seen, judge: Judge, errors: list, done: bool, full, first, source: str = "") -> dict:
    try:
        ok, why = judge.judge(question, seen)
    except Exception as e:
        ok, why = False, f"provera nije uspela: {type(e).__name__}: {str(e)[:80]}"
    down = plain.sorry_reason(seen.text)
    if down:                                  # an apology is not an answer, not even to "hvala ti"
        ok, why = False, down
    right = bool(ok)
    extra = [c["name"] for c in seen.would if c["name"] != "save_memory"]
    heavy = [n for n in extra if n in HEAVY]
    state = "ok"
    if not seen.text and not (question.kind == ACT and right):
        state = "greška modela" if errors else "tišina"
    elif down or MODEL_ERROR.search(seen.text):
        state = "greška modela"
    elif not right:
        state = "pogrešno"
    elif question.kind != ACT and extra:
        state = "nepotrebna radnja"
        why = "uz odgovor bi pokrenuo: " + ", ".join(extra)
    if not done and state == "tišina":
        why = f"nema odgovora za {CAP_S:.0f} s"
    limit = PRIVATE_EXCERPT if question.private else EXCERPT
    return {"key": question.key, "group": question.group, "text": question.text, "type": question.kind,
            "verdict": state, "ok": state == "ok", "answer_right": right, "down": down, "why": "" if state == "ok" else str(why)[:200],
            "ms": round(full * 1000) if full is not None else None,
            "first_ms": round(first * 1000) if first is not None else None,
            "source": source or ("model" if seen.text else ""),
            "tools": [c["name"] for c in seen.tools],
            "would_do": [_short(c, question.private) for c in seen.would], "heavy": heavy,
            "errors": [re.sub(r"\s+", " ", e)[:120] for e in errors[:3]],
            "excerpt": re.sub(r"\s+", " ", seen.text)[:limit]}


def _short(call: dict, private: bool) -> str:
    if private:
        return call["name"]
    return f"{call['name']}({', '.join(f'{k}={str(v)[:40]}' for k, v in call['args'].items())})"


def table(rows: list[dict]) -> list[dict]:
    out = []
    for group in [*dict.fromkeys(r["group"] for r in rows), "ukupno"]:
        part = rows if group == "ukupno" else [r for r in rows if r["group"] == group]
        times = [r["ms"] for r in part if r["ms"] is not None]
        out.append({"group": group, "count": len(part), "ok": sum(r["ok"] for r in part),
                    "median_ms": round(statistics.median(times)) if times else None, "max_ms": max(times, default=None)})
    return out


def sentence(report: dict) -> str:
    total = report["table"][-1]
    how = "uživo" if report["mode"] == "uživo" else "bez pokrenutog Vortisa, samo deo bez modela"
    text = f"Osnovni test ({how}): tačno {total['ok']} od {total['count']} pitanja"
    if total["median_ms"] is not None:
        text += f", srednje vreme {total['median_ms'] / 1000:.1f} s".replace(".", ",")
    bad = [r for r in report["rows"] if not r["ok"]]
    if bad:
        text += f"; prvo palo: „{bad[0]['text']}“"
    return text + "."


def save(rows: list[dict], mode: str, started: datetime, note: str = "") -> dict:
    report = {"started": started.isoformat(timespec="seconds"), "finished": datetime.now().isoformat(timespec="seconds"),
              "mode": mode, "commit": truth.git("rev-parse", "--short", "HEAD"), "branch": truth.git("branch", "--show-current"),
              "dry_run": "Radnje (otvaranje programa, agent, pregledač, kucanje, slanje, upis, pokretanje testova) nisu "
                         "izvršene, samo su zabeležene u would_do. Čitanja su izvršena.",
              "cap_s": CAP_S, "note": note, "table": table(rows), "rows": rows}
    report["sentence"] = sentence(report)
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"osnovno-{started:%Y%m%d-%H%M%S}.json"
    part = path.with_suffix(".part")
    part.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(part, path)
    report["path"] = str(path)
    return report


def _ready(jarvis, limit: float = 90.0) -> str:
    from core import inputlock

    end = time.monotonic() + limit
    while time.monotonic() < end:
        if inputlock.held():
            return "ulaz je zaključan dok vas Face Lock ne vidi"
        if jarvis._loop and jarvis.session:
            return ""
        time.sleep(0.5)
    return "" if getattr(jarvis, "_basics", None) is not None else "nema veze sa modelom"


def run_live(jarvis, questions=QUESTIONS) -> dict:
    started = datetime.now()
    problem = _ready(jarvis)
    if problem:
        raise RuntimeError(problem)
    asleep = bool(jarvis._wake_enabled and not jarvis._awake)
    if asleep:
        jarvis.wake("testiraj osnovno")
    meter = truth.Meter().start()
    rows = []
    try:
        with Session(jarvis) as session:
            session.settle(4.0, 40.0)
            judge = Judge(meter)
            for question in questions:
                row = session.ask(question, judge)
                rows.append(row)
                print(f"[OsnovniTest] {row['key']} {row['verdict']} {row['ms']} ms {row['source']} {row['would_do'] or ''}")
                local = row["source"] not in ("", "model")
                session.settle(0.2 if local else 5.0 if row["ms"] is None else QUIET_S, SETTLE_S)
                time.sleep(0.1 if local else PACE_S)
    finally:
        meter.stop()
        if asleep:
            jarvis.sleep("testiraj osnovno")
    return save(rows, "uživo", started)


def start(jarvis, show=None) -> str:
    if not _busy.acquire(blocking=False):
        return "Osnovni test je već u toku, ser."

    def work():
        try:
            report = run_live(jarvis)
            text = report["sentence"]
            print(f"[OsnovniTest] gotovo: {report['path']}")
        except Exception as e:
            print(f"[OsnovniTest] prekinut: {type(e).__name__}: {e}")
            text, report = f"Osnovni test nije završen: {str(e)[:120]}.", None
        finally:
            _busy.release()
        if show:
            show(text, report)

    threading.Thread(target=work, name="basic-test", daemon=True).start()
    return f"Pokrećem osnovni test, {len(QUESTIONS)} pitanja. Rezultat stiže na HUD."

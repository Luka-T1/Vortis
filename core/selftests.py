from __future__ import annotations

import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from core.formula.voice import plain

ROOT = Path(__file__).resolve().parents[1]
REPORTS = Path.home() / ".vortis" / "tests"
LIMIT_S = 900
AREAS = {
    "display": ("prikaz", r"prikaz|hud|ekran", r"hud|revolver|occlusion|lab|live|show_text|reports|plugins_panel|backdrop|home_menu"),
    "gestures": ("gestovi", r"gest|\bruk", r"gesture|hands|airshape|air_draw|inputlock"),
    "voice": ("glas", r"\bglas|govor", r"voice|wake|listener|speech|latency|read_aloud|killphrase|languages|session_rules"),
    "messages": ("poruke", r"poruk|porukama|obavestenj", r"outbox|chat_reader|send|notify|inbox|mailguard|social|confirm|attention|sender|phase1|duet|agenda|brief"),
    "formula": ("formula", r"formul", r"formula"),
    "logic": ("logika", r"logik", r""),
}
ROTATION = ("display", "logic", "gestures", "voice", "messages", "formula", "all")
_busy = threading.Lock()


@dataclass
class Outcome:
    area: str
    ok: bool
    passed: int
    failed: int
    seconds: float
    path: Path
    seed: int
    failures: tuple = ()

    def text(self) -> str:
        name = "svi testovi" if self.area == "all" else AREAS[self.area][0]
        if self.ok:
            return f"Test {name}: sve je u redu, prošlo {self.passed} za {self.seconds:.0f} s."
        if not self.passed and not self.failed:
            return f"Test {name}: nije završen, rezultat nije pouzdan. Izveštaj: {self.path}."
        first = f" Prvi pad: {self.failures[0]}." if self.failures else ""
        return f"Test {name}: palo {self.failed}, prošlo {self.passed}.{first} Izveštaj: {self.path}."


def area_of_file(name: str) -> str:
    stem = Path(name).stem.removeprefix("test_")
    for area in ("formula", "messages", "gestures", "voice", "display"):
        if re.search(AREAS[area][2], stem):
            return area
    return "logic"


def wants_basic(text: str) -> bool:
    return bool(re.search(r"\bosnovn", plain(text)))


def area_of_text(text: str) -> str:
    s = plain(text)
    if re.search(r"\bsv[ea]\b", s):
        return "all"
    return next((a for a, row in AREAS.items() if re.search(row[1], s)), "")


def command(area: str, seed: int) -> list[str]:
    out = [sys.executable.replace("pythonw.exe", "python.exe"), "-m", "pytest", "-q", "--no-header", "-p",
           "no:cacheprovider", f"--hypothesis-seed={seed}"]
    return out + ([] if area == "all" else ["-m", area])


_children: set = set()
_stopping = threading.Event()


def _run_child(cmd, timeout=None, capture_output=True, **more):
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **more) as p:
        _children.add(p)
        try:
            if _stopping.is_set():
                _end_tree(p.pid)
            out, err = p.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            _end_tree(p.pid)
            p.communicate()
            raise
        finally:
            _children.discard(p)
    return subprocess.CompletedProcess(cmd, p.returncode, out, err)


def _end_tree(pid: int) -> None:
    import psutil

    try:
        root = psutil.Process(pid)
        tree = [*root.children(recursive=True), root]
    except psutil.Error:
        return
    for p in tree:
        try:
            p.kill()
        except psutil.Error:
            pass


def stop() -> None:
    _stopping.set()
    for p in list(_children):
        _end_tree(p.pid)


def run(area: str, seed: int | None = None, runner=_run_child) -> Outcome:
    if area != "all" and area not in AREAS:
        raise ValueError(f"unknown test area {area}")
    seed = int(time.time()) % 1_000_000 if seed is None else seed
    env = {**os.environ, "VORTIS_SEND_ENABLED": "0", "PYTHONIOENCODING": "utf-8"}
    REPORTS.mkdir(parents=True, exist_ok=True)
    path = REPORTS / f"{time.strftime('%Y%m%d-%H%M%S')}-{area}.txt"
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
    began = time.monotonic()
    try:
        done = runner(command(area, seed), cwd=ROOT, env=env, capture_output=True, text=True, encoding="utf-8",
                      errors="replace", timeout=LIMIT_S, creationflags=flags)
        text, code = (done.stdout or "") + (done.stderr or ""), done.returncode
    except subprocess.TimeoutExpired:
        text, code = f"prekinuto posle {LIMIT_S} s", -1
    path.write_text(f"seed {seed}\n{text}", encoding="utf-8")

    def count(word):
        found = re.findall(rf"(\d+) {word}", text)
        return int(found[-1]) if found else 0

    passed, failed = count("passed"), count("failed") + count("errors?")
    names = tuple(re.findall(r"^(?:FAILED|ERROR) (\S+)", text, re.M))
    return Outcome(area, code == 0 and passed > 0, passed, failed, time.monotonic() - began, path, seed, names)


def start(area: str, show) -> str:
    if not _busy.acquire(blocking=False):
        return "Jedan test je već u toku."

    def work():
        try:
            show(run(area).text())
        except Exception as e:
            show(f"Test nije pokrenut: {e}.")
        finally:
            _busy.release()

    threading.Thread(target=work, name="self-tests", daemon=True).start()
    name = "sve testove" if area == "all" else f"test za oblast {AREAS[area][0]}"
    return f"Pokrećem {name}. Rezultat stiže na HUD."


def todays_area(day: date | None = None) -> str:
    return ROTATION[(day or date.today()).weekday()]


def daily(day: date | None = None, report=None, runner=_run_child) -> Outcome:
    out = run(todays_area(day), runner=runner)
    if not out.ok:
        if report is None:
            from core.duet_bridge import send_to_duet as report
        body = out.text() + f"\n\nSeed: {out.seed}\n\n" + "\n".join(f"- {n}" for n in out.failures[:20])
        report("bug_report", f"Pad testova: {out.area}", body, "high")
    return out

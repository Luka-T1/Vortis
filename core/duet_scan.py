from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from core import duet_bridge

ROOT = Path(__file__).resolve().parent.parent
GIT_TIMEOUT = 15
TEST_TIMEOUT = 90
QUICK_TESTS = ("tests/test_duet_bridge.py", "tests/test_duet_inbox.py")


def _git(*args: str) -> str:
    done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=GIT_TIMEOUT, shell=False)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or "git failed").strip()[:200])
    return done.stdout.strip()


def repo_state() -> list[str]:
    try:
        branch = _git("rev-parse", "--abbrev-ref", "HEAD")
        dirty = [ln for ln in _git("status", "--porcelain").splitlines() if ln.strip()]
        last = _git("log", "-1", "--format=%h %cI %s")
    except (OSError, RuntimeError, subprocess.SubprocessError) as e:
        return [f"- git: unavailable ({e})"]
    return [f"- branch: {branch}", f"- uncommitted files: {len(dirty)}", f"- last commit: {last}"]


def quick_tests() -> str:
    paths = [p for p in QUICK_TESTS if (ROOT / p).is_file()]
    if not paths:
        return "- quick tests: none found"
    command = [sys.executable, "-m", "pytest", "-q", "--no-header", "-p", "no:cacheprovider", *paths]
    try:
        done = subprocess.run(command, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=TEST_TIMEOUT, shell=False)
    except (OSError, subprocess.SubprocessError) as e:
        return f"- quick tests: not run ({type(e).__name__})"
    lines = [ln for ln in (done.stdout or "").splitlines() if ln.strip()]
    verdict = "passed" if done.returncode == 0 else f"failed (exit {done.returncode})"
    return f"- quick tests ({', '.join(paths)}): {verdict}: {lines[-1] if lines else ''}"


def study_cards() -> str:
    try:
        from core import srs

        stats = srs.stats()
    except Exception:
        return "- study cards: unavailable"
    return f"- study cards due: {stats['due']} of {stats['total']}"


def open_tasks() -> str:
    try:
        from core.tasks import ACTIVE, desktop

        eng = desktop.engine()
        if eng is None:
            return "- background tasks: engine not running"
        count = sum(1 for t in eng.list(200) if t.get("status") in ACTIVE)
    except Exception:
        return "- background tasks: unavailable"
    return f"- open background tasks: {count}"


def latency_lines() -> list[str]:
    try:
        from core import latency

        return latency.summary_lines()
    except Exception:
        return ["- latency: unavailable"]


def github_lines() -> list[str]:
    try:
        from core import github_inbox

        return github_inbox.scan_lines()
    except Exception:
        return ["- github: unavailable"]


def build() -> str:
    lines = ["# Vortis evening scan", "", "Counts and repository state only. No message contents, "
             "no personal data, no secrets.", "", "## Repository", *repo_state(), "", "## Checks",
             quick_tests(), "", "## Personal load", study_cards(), open_tasks(),
             "", "## GitHub waiting", *github_lines(),
             "", "## Latency today (p50/p95 per tool and model)", *latency_lines()]
    return "\n".join(lines)


def _already_sent_today() -> bool:
    today = duet_bridge._now().date()
    with duet_bridge._lock:
        sent = duet_bridge._ledger()["sent"]
    for entry in sent.values():
        when = duet_bridge.aware(entry.get("time"))
        if entry.get("type") == "scan" and when and when.astimezone().date() == today:
            return True
    return False


def run() -> str | None:
    if _already_sent_today():
        return None
    return duet_bridge.send_to_duet("scan", "Vortis evening scan", build(), priority="low")

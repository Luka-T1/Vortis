from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def git(*args: str, timeout: float = 60) -> str:
    done = subprocess.run(["git", *args], cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, creationflags=FLAGS)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or "git failed").strip().splitlines()[-1][:200])
    return done.stdout.strip()


def branch() -> str:
    return git("rev-parse", "--abbrev-ref", "HEAD")


def check() -> dict:
    name = branch()
    git("fetch", "--quiet", "origin", name, timeout=90)
    behind = int(git("rev-list", "--count", f"HEAD..origin/{name}") or 0)
    ahead = int(git("rev-list", "--count", f"origin/{name}..HEAD") or 0)
    subjects = git("log", "--format=%s", f"HEAD..origin/{name}").splitlines() if behind else []
    files = git("diff", "--name-only", f"HEAD...origin/{name}").splitlines() if behind else []
    return {"branch": name, "behind": behind, "ahead": ahead, "subjects": subjects, "files": files}


def describe(info: dict) -> str:
    if not info["behind"]:
        return "Everything is up to date."
    head = f"{info['behind']} update(s) on {info['branch']}"
    shown = "; ".join(info["subjects"][:5])
    more = f" and {len(info['subjects']) - 5} more" if len(info["subjects"]) > 5 else ""
    return f"{head}: {shown}{more}."


def needs_packages(files: list[str]) -> bool:
    return any(Path(f).name in ("requirements.txt", "pyproject.toml") for f in files)


def apply(info: dict) -> str:
    git("pull", "--ff-only", "origin", info["branch"], timeout=180)
    note = ""
    if needs_packages(info["files"]) and (ROOT / "requirements.txt").exists():
        py = ROOT / ".venv" / "Scripts" / "python.exe"
        exe = str(py if py.exists() else sys.executable)
        done = subprocess.run([exe, "-m", "pip", "install", "-q", "-r", "requirements.txt"], cwd=str(ROOT),
                              capture_output=True, text=True, timeout=900, creationflags=FLAGS)
        note = " Packages updated." if done.returncode == 0 else " Package update failed; check requirements."
    return f"Updated to {git('rev-parse', '--short', 'HEAD')}.{note}"


def restart() -> None:
    pyw = ROOT / ".venv" / "Scripts" / "pythonw.exe"
    exe = str(pyw if pyw.exists() else Path(sys.executable).with_name("pythonw.exe"))
    script = (f"Start-Sleep -Seconds 4; Start-Process -FilePath '{exe}' -ArgumentList 'vortis.pyw' "
              f"-WorkingDirectory '{ROOT}'")
    subprocess.Popen(["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", script], cwd=str(ROOT),
                     creationflags=getattr(subprocess, "DETACHED_PROCESS", 0)
                     | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    from core.instance import signal_running
    signal_running("quit")

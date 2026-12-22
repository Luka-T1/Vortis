from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def git(*args: str, timeout: float = 60, root: Path | None = None) -> str:
    done = subprocess.run(["git", *args], cwd=str(root or ROOT), capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, creationflags=FLAGS)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or done.stdout or "git failed").strip().splitlines()[-1][:200])
    return done.stdout.strip()


def branch(root: Path | None = None) -> str:
    return git("rev-parse", "--abbrev-ref", "HEAD", root=root)


def _local_only(name: str, note: str) -> dict:
    return {"branch": name, "behind": 0, "ahead": 0, "subjects": [], "files": [], "remote": False, "note": note}


def source(name: str, root: Path | None = None) -> str:
    """The remote this branch updates from: its own upstream remote, else 'private', else 'origin'."""
    remotes = git("remote", root=root).split()
    try:
        own = git("config", "--get", f"branch.{name}.remote", root=root)
    except RuntimeError:
        own = ""
    for candidate in (own, "private", "origin"):
        if candidate in remotes:
            return candidate
    return "origin"


def _main_gap(name: str, remote: str, root: Path | None) -> str:
    try:
        if not git("ls-remote", "--heads", remote, "main", timeout=90, root=root):
            return ""
        git("fetch", "--quiet", remote, "main", timeout=90, root=root)
        behind = int(git("rev-list", "--count", f"HEAD..{remote}/main", root=root) or 0)
    except (RuntimeError, ValueError):
        return ""
    if not behind:
        return f" It already contains everything on {remote}/main."
    return (f" It is {behind} commit(s) behind {remote}/main; bring those in by merging main into it "
            "(this is not done automatically).")


def check(root: Path | None = None) -> dict:
    name = branch(root)
    if name == "HEAD":
        return _local_only(name, "The repository is on a detached HEAD, so there is no branch to update from.")
    remote = source(name, root)
    if remote not in git("remote", root=root).split():
        return _local_only(name, f"Branch {name} has no remote named {remote}, so there is nothing to update from.")
    try:
        listed = git("ls-remote", "--heads", remote, name, timeout=90, root=root)
    except RuntimeError as e:
        raise RuntimeError(f"cannot reach {remote}: {e}") from None
    if not listed:
        return _local_only(name, f"Branch {name} exists only on this computer and has no counterpart on {remote}, "
                                 "so there is nothing to update from." + _main_gap(name, remote, root))
    git("fetch", "--quiet", remote, name, timeout=90, root=root)
    behind = int(git("rev-list", "--count", f"HEAD..{remote}/{name}", root=root) or 0)
    ahead = int(git("rev-list", "--count", f"{remote}/{name}..HEAD", root=root) or 0)
    subjects = git("log", "--format=%s", f"HEAD..{remote}/{name}", root=root).splitlines() if behind else []
    files = git("diff", "--name-only", f"HEAD...{remote}/{name}", root=root).splitlines() if behind else []
    return {"branch": name, "behind": behind, "ahead": ahead, "subjects": subjects, "files": files, "remote": True,
            "source": remote}


def describe(info: dict) -> str:
    if info.get("note"):
        return info["note"]
    if not info["behind"]:
        return "Everything is up to date."
    head = f"{info['behind']} update(s) on {info['branch']}"
    shown = "; ".join(info["subjects"][:5])
    more = f" and {len(info['subjects']) - 5} more" if len(info["subjects"]) > 5 else ""
    return f"{head}: {shown}{more}."


def needs_packages(files: list[str]) -> bool:
    return any(Path(f).name in ("requirements.txt", "pyproject.toml") for f in files)


def apply(info: dict) -> str:
    git("pull", "--ff-only", info.get("source", "origin"), info["branch"], timeout=180)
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

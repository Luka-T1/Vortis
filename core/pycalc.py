from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

LIMIT = 6000
TIMEOUT = 45.0
GUARD = """import os as _os, sys as _sys
def _vortis_guard():
    norm = lambda p: _os.path.normcase(_os.path.realpath(_os.fsdecode(p)))
    home = _os.path.expanduser("~")
    root = norm(_os.getcwd())
    private = tuple(norm(_os.path.join(home, d)) for d in (".vortis", ".ssh", ".claude", ".aws", ".config"))
    banned = ("socket.connect", "socket.getaddrinfo", "socket.bind", "subprocess.Popen", "os.system",
              "os.exec", "os.posix_spawn", "os.spawn", "os.startfile", "os.kill", "winreg.", "shutil.rmtree")
    moving = ("os.remove", "os.rmdir", "os.rename", "os.replace", "os.chmod", "os.truncate")
    write_flags = _os.O_WRONLY | _os.O_RDWR | _os.O_APPEND | _os.O_CREAT | _os.O_TRUNC
    busy = []

    def inside(p, base):
        return p == base or p.startswith(base.rstrip(_os.sep) + _os.sep)

    def hook(event, args):
        if busy:
            return
        if event.startswith(banned):
            raise PermissionError(f"{event} is not allowed in the calculator")
        if event != "open" and not event.startswith(moving):
            return
        target = args[0] if args else None
        if target is None or isinstance(target, int):
            return
        busy.append(1)
        try:
            p = norm(target)
        finally:
            busy.clear()
        if any(inside(p, d) for d in private) or p.endswith(".env"):
            raise PermissionError("private files are not readable from the calculator")
        if event == "open":
            mode, flags = args[1], args[2] if len(args) > 2 else 0
            writing = any(c in str(mode or "") for c in "wax+") or bool((flags or 0) & write_flags)
        else:
            writing = True
        if writing and not inside(p, root):
            raise PermissionError("the calculator may only write inside its own folder")

    _sys.addaudithook(hook)
_vortis_guard()
del _vortis_guard
import runpy
runpy.run_path("calc.py", run_name="__main__")
"""
PRELUDE = "import math, statistics, fractions, decimal\n"


def _python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        alt = exe.with_name("python.exe")
        if alt.exists():
            return str(alt)
    return str(exe)


def run(code: str, timeout: float = TIMEOUT, limit: int = LIMIT) -> str:
    code = (code or "").strip()
    if not code:
        return "error: no code"
    with tempfile.TemporaryDirectory(prefix="vortis-calc-") as tmp:
        script = Path(tmp) / "calc.py"
        script.write_text(PRELUDE + code + "\n", encoding="utf-8")
        (Path(tmp) / "guard.py").write_text(GUARD, encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.upper().endswith(("KEY", "TOKEN", "SECRET"))}
        env["MPLBACKEND"] = "Agg"
        env["MPLCONFIGDIR"] = tmp
        env["TMP"] = env["TEMP"] = env["TMPDIR"] = tmp
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            done = subprocess.run([_python(), "-I", "-X", "utf8", "guard.py"], capture_output=True, text=True,
                                  encoding="utf-8", errors="replace", timeout=timeout, cwd=tmp, env=env,
                                  creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            return f"error: stopped after {timeout:.0f} s"
    out = (done.stdout or "").strip()
    err = (done.stderr or "").strip()
    if done.returncode != 0:
        tail = err.splitlines()[-6:]
        out = (out + "\n" if out else "") + "error:\n" + "\n".join(tail)
    elif not out:
        out = "(no output: print the values you need)"
    return out if len(out) <= limit else out[:limit] + "\n... (cut)"

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

LIMIT = 6000
TIMEOUT = 45.0
PRELUDE = "import math, statistics, fractions, decimal\n"


def _python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        alt = exe.with_name("python.exe")
        if alt.exists():
            return str(alt)
    return str(exe)


def run(code: str, timeout: float = TIMEOUT) -> str:
    code = (code or "").strip()
    if not code:
        return "error: no code"
    with tempfile.TemporaryDirectory(prefix="vortis-calc-") as tmp:
        script = Path(tmp) / "calc.py"
        script.write_text(PRELUDE + code + "\n", encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.upper().endswith(("KEY", "TOKEN", "SECRET"))}
        env["MPLBACKEND"] = "Agg"
        env["PYTHONIOENCODING"] = "utf-8"
        try:
            done = subprocess.run([_python(), "-I", str(script)], capture_output=True, text=True,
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
    return out if len(out) <= LIMIT else out[:LIMIT] + "\n... (cut)"

from __future__ import annotations

import json
from pathlib import Path

from core import pycalc

WORKER = Path(__file__).with_name("solve_worker.py")
TIMEOUT = 15.0
LIMIT = 120_000


def solve(request: dict, timeout: float = TIMEOUT) -> dict:
    code = f"REQUEST = {json.dumps(request, ensure_ascii=False)!r}\n" + WORKER.read_text(encoding="utf-8")
    out = pycalc.run(code, timeout=timeout, limit=LIMIT)
    for line in reversed(out.splitlines()):
        if line.startswith("@@"):
            try:
                return json.loads(line[2:])
            except ValueError:
                break
    if "No module named 'sympy'" in out:
        return {"ok": False, "why": "sympy is not installed (pip install -r requirements.txt)"}
    if out.startswith("error: stopped"):
        return {"ok": False, "why": "it took too long to solve exactly"}
    return {"ok": False, "why": "the solver failed"}

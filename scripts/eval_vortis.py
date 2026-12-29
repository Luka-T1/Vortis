"""One command for the Vortis eval set: accuracy, latency and cost.

  python scripts/eval_vortis.py             run the set in a throwaway home folder (no model, no network)
  python scripts/eval_vortis.py --metrics   baseline from the latency and token logs on this computer
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run_set(reports: Path) -> int:
    from core import latency
    from core.evalset import cases

    root = cases.seed()
    rows = []
    for group, name, run, check in cases.cases(root):
        started = time.perf_counter()
        try:
            out = run()
            ok, detail = bool(check(out)), str(out)[:200]
        except Exception as e:
            ok, detail = False, f"{type(e).__name__}: {e}"
        rows.append({"group": group, "name": name, "ok": ok, "ms": round((time.perf_counter() - started) * 1000, 1),
                     "detail": detail})
    times = [r["ms"] for r in rows]
    passed = sum(r["ok"] for r in rows)
    report = {"at": datetime.now().isoformat(timespec="seconds"), "passed": passed, "total": len(rows),
              "p50_ms": latency._percentile(times, 0.5), "p95_ms": latency._percentile(times, 0.95),
              "tokens": 0, "cost": 0, "rows": rows}
    reports.mkdir(parents=True, exist_ok=True)
    path = reports / f"eval-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for group in dict.fromkeys(r["group"] for r in rows):
        part = [r for r in rows if r["group"] == group]
        print(f"{group}: {sum(r['ok'] for r in part)}/{len(part)}")
    for r in rows:
        if not r["ok"]:
            print(f"  PALO {r['group']} / {r['name']}: {r['detail']}")
    print(f"Tačno {passed}/{len(rows)}, p50 {report['p50_ms']} ms, p95 {report['p95_ms']} ms, "
          f"0 tokena (bez modela). Izveštaj: {path}")
    return 0 if passed == len(rows) else 1


def main(argv: list[str]) -> int:
    sys.path.insert(0, str(ROOT))
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if "--metrics" in argv:
        from core.evalset import metrics

        print(metrics.baseline())
        return 0
    reports = Path.home() / ".vortis" / "tests"
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        os.environ["HOME"] = os.environ["USERPROFILE"] = home
        return run_set(reports)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

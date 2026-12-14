from __future__ import annotations

import json
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

DIR = Path.home() / ".vortis" / "metrics"
KEEP_DAYS = 14
PREFIX = "latency-"

_lock = threading.Lock()
_pruned: str = ""


def _path(day: datetime) -> Path:
    return DIR / f"{PREFIX}{day:%Y%m%d}.jsonl"


def _prune(today: datetime) -> None:
    global _pruned
    stamp = f"{today:%Y%m%d}"
    if _pruned == stamp:
        return
    _pruned = stamp
    cutoff = f"{PREFIX}{today - timedelta(days=KEEP_DAYS):%Y%m%d}.jsonl"
    try:
        for path in DIR.glob(f"{PREFIX}*.jsonl"):
            if path.name < cutoff:
                path.unlink(missing_ok=True)
    except OSError:
        pass


def record(kind: str, name: str, started: float, ok: bool = True, now: datetime | None = None) -> None:
    try:
        duration = round((time.monotonic() - started) * 1000)
        moment = now or datetime.now()
        line = json.dumps({"t": moment.strftime("%H:%M:%S"), "kind": kind, "name": str(name)[:80],
                           "ms": duration, "ok": bool(ok)}, ensure_ascii=False)
        with _lock:
            DIR.mkdir(parents=True, exist_ok=True)
            _prune(moment)
            with open(_path(moment), "a", encoding="utf-8", newline="\n") as handle:
                handle.write(line + "\n")
    except Exception:
        pass


def _percentile(values: list[int], share: float) -> int:
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int(round(share * len(ordered) + 0.5)) - 1))
    return ordered[index]


def summary(day: datetime | None = None) -> dict[str, dict]:
    moment = day or datetime.now()
    groups: dict[str, list[tuple[int, bool]]] = {}
    try:
        lines = _path(moment).read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    for line in lines:
        try:
            row = json.loads(line)
            key = f"{row['kind']}:{row['name']}"
            groups.setdefault(key, []).append((int(row["ms"]), bool(row["ok"])))
        except (ValueError, KeyError, TypeError):
            continue
    result = {}
    for key, rows in groups.items():
        times = [ms for ms, _ in rows]
        result[key] = {"n": len(rows), "errors": sum(1 for _, ok in rows if not ok),
                       "p50": _percentile(times, 0.5), "p95": _percentile(times, 0.95)}
    return result


def summary_lines(day: datetime | None = None, limit: int = 12) -> list[str]:
    data = summary(day)
    if not data:
        return ["- latency: nothing recorded today"]
    ranked = sorted(data.items(), key=lambda item: (-item[1]["p95"], item[0]))[:limit]
    return [f"- {key}: n={v['n']} p50={v['p50']}ms p95={v['p95']}ms errors={v['errors']}"
            for key, v in ranked]

"""Baseline from what Vortis already records on this computer: latency, errors and Claude tokens."""
from __future__ import annotations

from datetime import datetime, timedelta

from core import latency, usage


def baseline(days: int = latency.KEEP_DAYS, now: datetime | None = None) -> str:
    moment = now or datetime.now()
    total: dict[str, dict] = {}
    for back in range(days):
        for key, row in latency.summary(moment - timedelta(days=back)).items():
            seen = total.setdefault(key, {"n": 0, "errors": 0, "p95": 0, "p50": []})
            seen["n"] += row["n"]
            seen["errors"] += row["errors"]
            seen["p95"] = max(seen["p95"], row["p95"])
            seen["p50"].append(row["p50"])
    if not total:
        return "Nema zabeleženih merenja na ovom računaru."

    def line(item):
        key, v = item
        p50 = sorted(v["p50"])[len(v["p50"]) // 2]
        return f"| {key} | {v['n']} | {p50} | {v['p95']} | {100 * v['errors'] / v['n']:.0f}% |"

    head = ["| šta | poziva | p50 ms (srednji dan) | p95 ms (najgori dan) | greške |", "|---|---|---|---|---|"]
    failing = sorted((i for i in total.items() if i[1]["errors"]), key=lambda i: -i[1]["errors"])[:3]
    slow = sorted(total.items(), key=lambda i: -i[1]["p95"])[:3]
    out = [f"Poslednjih {days} dana", "", *head, *map(line, sorted(total.items())), "", "Najčešće greške:", ""]
    out += [*head, *map(line, failing)] if failing else ["Nema zabeleženih grešaka."]
    out += ["", "Najsporije:", "", *head, *map(line, slow), "", usage.summary()]
    return "\n".join(out)

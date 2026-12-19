"""Repo suggestions by interests: GitHub repository search, read only, never repeated."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from core import github_inbox, readonly_guard, social_state

INTERESTS_PATH = social_state.HOME / "social_interests.json"
STATE = social_state.HOME / "repo_suggestions.json"
SHOWN_LIMIT = 1500
DEFAULT_INTERESTS = {
    "robotika i samopopravljive mašine": ["self-healing robot", "fault tolerant robotics"],
    "neurokompjuting": ["neuromorphic computing", "spiking neural network"],
    "orkestracija agenata": ["agent orchestration", "multi-agent framework"],
    "Formula Student i dinamika vozila": ["formula student", "vehicle dynamics simulation"],
    "automatizacija CAD-a": ["cad automation", "cadquery"],
}
SAFE = re.compile(r"[^A-Za-z0-9 .+\-]")
NAME = re.compile(r"[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+")


def interests() -> dict:
    data = social_state.load(INTERESTS_PATH).get("interests")
    out = {}
    if isinstance(data, dict):
        for label, queries in data.items():
            queries = [queries] if isinstance(queries, str) else queries
            keep = [" ".join(SAFE.sub(" ", str(q)).split())[:60] for q in queries or []][:4]
            keep = [q for q in keep if q]
            if keep:
                out[social_state.clean(label, 60) or "interes"] = keep
    return out or DEFAULT_INTERESTS


def _gh(*args):
    return readonly_guard.run_gh(args)


def suggest(limit: int = 5, gh=None, now: datetime | None = None, skip_owners=(), commit: bool = True) -> list[dict]:
    gh = gh or _gh
    moment = now or datetime.now(timezone.utc)
    cutoff = (moment - timedelta(days=180)).strftime("%Y-%m-%d")
    with social_state._lock:
        state = social_state.load(STATE)
        shown = list(state.get("shown", []))
        taken = set(shown)
        pools = []
        for label, queries in interests().items():
            pool = []
            for q in queries:
                try:
                    found = gh("api", "-X", "GET", "search/repositories", "-f",
                               f"q={q} stars:>30 pushed:>{cutoff} archived:false fork:false",
                               "-f", "sort=stars", "-f", "per_page=10")
                except (RuntimeError, OSError, ValueError):
                    continue
                pool += [(label, r) for r in found.get("items", []) if isinstance(r, dict)] if isinstance(found, dict) else []
            pools.append(pool)
        picks, skip = [], {s.lower() for s in skip_owners}
        while len(picks) < limit and any(pools):
            for pool in pools:
                while pool:
                    label, repo = pool.pop(0)
                    name = str(repo.get("full_name") or "")
                    if (not NAME.fullmatch(name) or name in taken or name.split("/")[0].lower() in skip
                            or github_inbox.blocked(name, repo.get("description"))):
                        continue
                    taken.add(name)
                    desc = social_state.clean(repo.get("description") or "bez opisa", 90)
                    lang = social_state.clean(repo.get("language") or "", 20)
                    stars = int(repo.get("stargazers_count") or 0)
                    reason = f"{label}: {desc} ({stars} zvezdica{', ' + lang if lang else ''})"
                    picks.append({"repo": name, "reason": reason, "url": "https://github.com/" + name})
                    break
                if len(picks) >= limit:
                    break
        if commit and picks:
            state["shown"] = (shown + [p["repo"] for p in picks])[-SHOWN_LIMIT:]
            social_state.save(STATE, state)
    return picks

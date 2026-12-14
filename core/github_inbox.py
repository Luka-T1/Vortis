from __future__ import annotations

import json
import shutil
import subprocess
from datetime import datetime, timezone

BLOCKED = ("realware",)
TIMEOUT = 25
LIMIT = 30
REASONS = {"review_requested": "review", "mention": "pomen", "team_mention": "pomen",
           "assign": "dodeljeno", "author": "odgovor", "comment": "komentar", "ci_activity": "CI"}
SEARCH_FIELDS = "repository,title,number,url,updatedAt"


def blocked(*parts) -> bool:
    text = " ".join(str(p or "") for p in parts).lower()
    return any(name in text for name in BLOCKED)


def _gh(*args: str):
    exe = shutil.which("gh")
    if not exe:
        raise RuntimeError("gh is not installed")
    done = subprocess.run([exe, *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=TIMEOUT, shell=False)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or "gh failed").strip()[:160])
    return json.loads(done.stdout or "[]")


def _when(value) -> datetime:
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return datetime.fromtimestamp(0, timezone.utc)
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def _notification_items(rows: list) -> list[dict]:
    items = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        repo = (row.get("repository") or {}).get("full_name") or ""
        subject = row.get("subject") or {}
        title = subject.get("title") or ""
        if blocked(repo, title, subject.get("url"), (row.get("repository") or {}).get("name")):
            continue
        items.append({"kind": REASONS.get(row.get("reason"), "obaveštenje"), "repo": repo, "title": title,
                      "type": subject.get("type") or "", "reason": row.get("reason") or "",
                      "sender": (row.get("subject") or {}).get("sender") or "",
                      "when": _when(row.get("updated_at"))})
    return items


def _search_items(rows: list, kind: str) -> list[dict]:
    items = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        repo_info = row.get("repository") or {}
        repo = repo_info.get("nameWithOwner") or repo_info.get("name") or ""
        if blocked(repo, row.get("title"), row.get("url")):
            continue
        items.append({"kind": kind, "repo": repo, "title": row.get("title") or "",
                      "type": "PullRequest", "when": _when(row.get("updatedAt"))})
    return items


def collect() -> list[dict]:
    items: list[dict] = []
    failures = 0
    for call in (
        lambda: _notification_items(_gh("api", "notifications")),
        lambda: _search_items(_gh("search", "prs", "--review-requested=@me", "--state=open",
                                  "--json", SEARCH_FIELDS), "review"),
    ):
        try:
            items.extend(call())
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError):
            failures += 1
    if failures == 2:
        raise RuntimeError("GitHub is not reachable")
    seen = set()
    unique = []
    for item in sorted(items, key=lambda i: i["when"], reverse=True):
        key = (item["repo"], item["title"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique[:LIMIT]


def items() -> list[dict]:
    try:
        return collect()
    except Exception:
        return []


def line(item: dict) -> str:
    return f"{item['kind']}: {item['repo']} - {item['title']}"[:160]


def summary(limit: int = 8) -> str:
    try:
        found = collect()
    except Exception:
        return "Ser, GitHub trenutno nije dostupan (proveri gh auth status)."
    if not found:
        return "Na GitHub-u nema ničeg što čeka tebe, ser."
    reviews = sum(1 for i in found if i["kind"] == "review")
    head = f"GitHub: {len(found)} stavki, od toga {reviews} čeka tvoj review."
    return head + "\n" + "\n".join("- " + line(i) for i in found[:limit])


def scan_lines(limit: int = 10) -> list[str]:
    try:
        found = collect()
    except Exception:
        return ["- github: unavailable"]
    if not found:
        return ["- github: nothing waiting"]
    return [f"- github items waiting: {len(found)}"] + ["  - " + line(i) for i in found[:limit]]

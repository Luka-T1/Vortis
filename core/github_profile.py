"""Own GitHub account since the last check: stars, followers, issues, PRs, mentions, repo activity.

GET requests only, through core.readonly_guard and the gh CLI.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from core import github_inbox, readonly_guard, social_state

STATE = social_state.HOME / "github_profile.json"
SEEN_LIMIT = 300
FOLLOWER_CAP = 300
ITEM_CAP = 20
URL_RE = re.compile(r"https://github\.com/[A-Za-z0-9_.\-]+(?:/[A-Za-z0-9_.\-]+){0,3}(?:#[\w\-]+)?")


def _gh(*args):
    return readonly_guard.run_gh(args)


def _url(value, fallback="https://github.com/") -> str:
    return value if isinstance(value, str) and URL_RE.fullmatch(value) else fallback


def _query(path: str, **fields) -> tuple:
    out = ["api", "-X", "GET", path]
    for key, value in fields.items():
        out += ["-f", f"{key}={value}"]
    return tuple(out)


def _since(state: dict) -> str:
    try:
        moment = datetime.fromisoformat(state["checked"])
    except (KeyError, ValueError, TypeError):
        return ""
    return (moment - timedelta(minutes=5)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def check(gh=None, now: datetime | None = None, commit: bool = True) -> dict:
    gh = gh or _gh
    moment = now or datetime.now(timezone.utc)
    with social_state._lock:
        state = social_state.load(STATE)
        baseline = "checked" not in state
        user = gh("api", "user")
        login = str(user.get("login") or "")
        if not login:
            raise RuntimeError("GitHub account unknown")
        result = {"login": login, "baseline": baseline, "followers": int(user.get("followers") or 0),
                  "new_followers": [], "new_stars": [], "issues": [], "mentions": [], "activity": [], "notes": []}
        seen_events = list(state.get("events", []))

        def part(name, call):
            try:
                return call()
            except (RuntimeError, OSError, ValueError, TypeError) as exc:
                result["notes"].append(f"{name}: {str(exc)[:60]}")
                return None

        repos = part("repos", lambda: gh(*_query("user/repos", per_page=100, sort="pushed", affiliation="owner")))
        stars = {r["full_name"]: int(r.get("stargazers_count") or 0) for r in repos or []
                 if isinstance(r, dict) and r.get("full_name") and not github_inbox.blocked(r["full_name"])}
        if repos is not None:
            old = state.get("stars", {})
            if not baseline:
                result["new_stars"] = sorted(((n, c - old.get(n, 0)) for n, c in stars.items()
                                              if c > old.get(n, 0) and n in old), key=lambda t: -t[1])[:ITEM_CAP]
        fol = part("followers", lambda: gh(*_query("user/followers", per_page=100)))
        logins = [str(f.get("login")) for f in fol or [] if isinstance(f, dict) and f.get("login")][:FOLLOWER_CAP]
        if fol is not None and not baseline:
            result["new_followers"] = [n for n in logins if n not in set(state.get("followers", []))][:ITEM_CAP]
        since = _since(state)
        if since:
            found = part("issues", lambda: gh(*_query("search/issues", q=f"user:{login} -author:{login} updated:>={since}",
                                                       per_page=ITEM_CAP, sort="updated")))
            for row in (found or {}).get("items", []) if isinstance(found, dict) else []:
                if not isinstance(row, dict) or github_inbox.blocked(row.get("repository_url"), row.get("title")):
                    continue
                repo = str(row.get("repository_url") or "").replace("https://api.github.com/repos/", "")
                result["issues"].append({"kind": "pr" if row.get("pull_request") else "issue", "repo": repo,
                                         "title": social_state.clean(row.get("title")), "url": _url(row.get("html_url"))})
        notes = part("notifications", lambda: github_inbox._notification_items(gh("api", "notifications")))
        for item in notes or []:
            if item["kind"] in ("pomen", "review", "dodeljeno"):
                result["mentions"].append({"kind": item["kind"], "repo": item["repo"],
                                           "title": social_state.clean(item["title"]),
                                           "url": "https://github.com/" + item["repo"] if item["repo"] else "https://github.com/"})
        events = part("events", lambda: gh(*_query(f"users/{login}/received_events", per_page=30)))
        fresh = []
        for ev in events or []:
            if not isinstance(ev, dict) or str(ev.get("id")) in seen_events:
                continue
            fresh.append(str(ev.get("id")))
            repo = str((ev.get("repo") or {}).get("name") or "")
            who = str((ev.get("actor") or {}).get("login") or "")
            if baseline or not repo.startswith(login + "/") or who == login or github_inbox.blocked(repo):
                continue
            result["activity"].append({"type": str(ev.get("type") or "")[:30], "repo": repo, "who": who,
                                       "url": _url("https://github.com/" + repo)})
        result["activity"] = result["activity"][:ITEM_CAP]
        if commit:
            state.update(checked=moment.isoformat(), stars=stars or state.get("stars", {}),
                         followers=logins or state.get("followers", []),
                         events=(seen_events + fresh)[-SEEN_LIMIT:])
            social_state.save(STATE, state)
    return result


def counts(res: dict) -> str:
    if res["baseline"]:
        return "prvo merenje, od sada pratim promene"
    parts = [(len(res["new_stars"]) and sum(c for _, c in res["new_stars"]), "novih zvezdica"),
             (len(res["new_followers"]), "novih pratilaca"), (len(res["issues"]), "issue/PR"),
             (len(res["mentions"]), "pomena i review-a"), (len(res["activity"]), "aktivnosti u repoima")]
    text = ", ".join(f"{n} {label}" for n, label in parts if n)
    return text or "nema promena"

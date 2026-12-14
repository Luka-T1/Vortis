from __future__ import annotations

from datetime import datetime, timezone

from core import confirm, github_inbox, notify_cache, outbox

TOP = 3


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo else value.astimezone()


def gather(now: datetime | None = None) -> list[dict]:
    moment = now or datetime.now().astimezone()
    items: list[dict] = []
    for entry in notify_cache.unanswered(moment):
        items.append({"source": "poruka", "title": f"{entry['app']}: {entry['who']}",
                      "detail": entry["text"], "when": _aware(datetime.fromisoformat(entry["time"]))})
    for entry in github_inbox.items():
        items.append({"source": "github", "title": f"{entry['kind']}: {entry['repo']}",
                      "detail": entry["title"], "when": _aware(entry["when"])})
    draft = outbox.pending()
    if draft is not None:
        items.append({"source": "nacrt", "title": f"Nacrt za {draft.to} čeka potvrdu",
                      "detail": draft.text[:80],
                      "when": datetime.fromtimestamp(draft.created, timezone.utc)})
    elif confirm.pending_key():
        items.append({"source": "potvrda", "title": confirm.pending_title(), "detail": "", "when": moment})
    items.sort(key=lambda i: i["when"])
    return items


def age(when: datetime, now: datetime) -> str:
    minutes = max(0, int((now - when).total_seconds() // 60))
    if minutes < 60:
        return f"{minutes} min"
    return f"{minutes // 60} h"


def count(now: datetime | None = None) -> int:
    return len(gather(now))


def spoken(items: list[dict], now: datetime, limit: int = TOP) -> str:
    if not items:
        return "Ništa ne čeka vaš odgovor, ser."
    parts = [f"{i['title']} ({age(i['when'], now)})" for i in items[:limit]]
    extra = f" i još {len(items) - limit}" if len(items) > limit else ""
    return f"Čeka vaš odgovor: {len(items)}. Najstarije: " + "; ".join(parts) + extra + "."


def card(items: list[dict], now: datetime) -> tuple[str, str]:
    lines = [f"{age(i['when'], now):>6}  [{i['source']}] {i['title']}" + (f" - {i['detail']}" if i["detail"] else "")
             for i in items]
    return "ŠTA TRAŽI VAŠ ODGOVOR", "\n".join(lines) if lines else "Ništa ne čeka odgovor."


def report(now: datetime | None = None) -> tuple[str, str, str]:
    moment = now or datetime.now().astimezone()
    items = gather(moment)
    title, body = card(items, moment)
    return spoken(items, moment), title, body

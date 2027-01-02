"""
BackgroundMonitor — user-configured topic watching.
Checks DDG news once per day per topic; alerts JARVIS when a new headline appears.
No crypto, no finance, no uninvited tracking.
"""
import copy
import hashlib
import re
from contextlib import contextmanager
from datetime import datetime


# ── Blocked categories (never monitor regardless of what user says) ────────────

_BLOCKED = {
    # Brand / asset names — spelled the same in every language
    "bitcoin", "ethereum", "dogecoin", "solana", "binance",
    "nft", "blockchain", "defi", "altcoin", "memecoin", "coin", "token",
    # spellings of the "crypto" root across different languages
    "crypto", "kripto", "cripto", "krypto", "крипто", "仮想通貨", "暗号資産",
    "cryptocurrency",
}

def _is_blocked(topic: str) -> bool:
    t = topic.lower()
    return any(word in t for word in _BLOCKED)


# ── Slug / hash helpers ────────────────────────────────────────────────────────

def _slug(topic: str) -> str:
    return re.sub(r"[\W_]+", "_", topic.lower().strip())[:40].strip("_")

def _title_hash(title: str) -> str:
    return hashlib.md5(title.encode("utf-8", errors="ignore")).hexdigest()[:12]


# ── Memory I/O ─────────────────────────────────────────────────────────────────

def _load() -> dict:
    from memory.memory_manager import load_memory
    data = load_memory().get("monitors", {})
    return data if isinstance(data, dict) else {}

@contextmanager
def _editing():
    from memory import memory_manager as mm
    with mm._lock:
        memory = mm._read()
        monitors = memory.get("monitors")
        if not isinstance(monitors, dict):
            monitors = memory["monitors"] = {}
        before = copy.deepcopy(monitors)
        yield monitors
        if monitors != before:
            mm._write(memory)


def _find(monitors: dict, topic: str) -> str | None:
    slug = _slug(topic)
    if slug in monitors:
        return slug
    return next((k for k, v in monitors.items() if v.get("topic", "").lower() == topic.lower()), None)


# ── Public API ─────────────────────────────────────────────────────────────────

def add_monitor(topic: str) -> str:
    topic = topic.strip()
    if not topic:
        return "Please specify a topic to monitor."
    if _is_blocked(topic):
        return "I don't monitor crypto or financial topics."
    with _editing() as monitors:
        known = _find(monitors, topic)
        if known is not None:
            return f"Already monitoring: {monitors[known]['topic']}"
        monitors[_slug(topic)] = {
            "topic":      topic,
            "added":      datetime.now().strftime("%Y-%m-%d"),
            "last_check": "",
            "last_hash":  "",
        }
    print(f"[Monitor] ➕ Added: {topic}")
    return f"Now monitoring: {topic}"


def remove_monitor(topic: str) -> str:
    topic = topic.strip().lower()
    with _editing() as monitors:
        # exact slug match first
        key = _find(monitors, topic)
        # partial match fallback
        if key is None:
            key = next((k for k, v in monitors.items() if topic in v.get("topic", "").lower()), None)
        if key is not None:
            return f"Stopped monitoring: {monitors.pop(key)['topic']}"
    return f"Not found in monitored topics: {topic}"


def list_monitors() -> list[str]:
    return [v.get("topic", k) for k, v in _load().items()]


def check_all() -> list[str]:
    """
    Run all pending topic checks (once per day per topic).
    Returns a list of [MONITOR_ALERT] strings — empty if nothing new.
    """
    from actions.web_search import _ddg_news

    monitors = _load()
    if not monitors:
        return []

    today   = datetime.now().strftime("%Y-%m-%d")
    alerts  = []
    checked = {}

    for slug, data in monitors.items():
        if data.get("last_check") == today:
            continue                     # already checked today

        topic = data.get("topic", slug)
        try:
            results = _ddg_news(topic, max_results=5)
            if not results:
                checked[slug] = {"last_check": today}
                continue

            top   = results[0]
            title = top.get("title", "").strip()
            if not title:
                continue

            h = _title_hash(title)
            checked[slug] = {"last_check": today}

            if h == data.get("last_hash"):
                continue                 # same headline as last check — no alert

            checked[slug]["last_hash"] = h

            snippet = top.get("snippet", "")[:150]
            source  = top.get("source", "")
            parts   = [f"[MONITOR_ALERT] {topic}", f"Headline: {title}"]
            if snippet:
                parts.append(snippet)
            if source:
                parts.append(f"Source: {source}")
            alerts.append("\n".join(parts))
            print(f"[Monitor] 🔔 New headline for '{topic}': {title[:60]}")

        except Exception as e:
            print(f"[Monitor] ⚠️ Check failed for '{topic}': {e}")

    if checked:
        with _editing() as fresh:
            for slug, fields in checked.items():
                if slug in fresh and fresh[slug].get("topic") == monitors[slug].get("topic"):
                    fresh[slug].update(fields)

    return alerts

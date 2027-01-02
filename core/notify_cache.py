from __future__ import annotations

import asyncio
import json
import logging
import re
import sys
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from core import names

log = logging.getLogger("vortis.notify")

HOME = Path.home() / ".vortis"
CACHE = HOME / "notify_cache.jsonl"
KEEP = timedelta(hours=24)
TEXT_LIMIT = 80
WHO_LIMIT = 40
SPEAK_GAP = 180.0
SPEAK_PER_HOUR = 6

SETTINGS_PATH = "Podešavanja > Privatnost i bezbednost > Obaveštenja (Settings > Privacy & security > Notifications)"
DENIED = ("Ser, Windows ne dozvoljava čitanje obaveštenja. Uključite pristup u: "
          + SETTINGS_PATH + ", pa dozvolite pristup obaveštenjima i pokušajte ponovo.")
UNAVAILABLE = "Ser, čitanje Windows obaveštenja trenutno nije dostupno na ovom računaru."

APPS = {
    "whatsapp": ("whatsapp",),
    "linkedin": ("linkedin",),
    "facebook": ("facebook", "messenger"),
    "x": ("twitter", "x corp"),
    "discord": ("discord",),
    "browser": ("chrome", "msedge", "microsoft edge", "firefox", "brave", "opera", "vivaldi"),
}
SITES = {
    "instagram": ("instagram",),
    "linkedin": ("linkedin",),
    "facebook": ("facebook", "messenger"),
    "x": ("x.com", "twitter"),
    "discord": ("discord",),
    "gmail": ("gmail", "mail.google.com"),
}
LABELS = {"whatsapp": "WhatsApp", "instagram": "Instagram", "linkedin": "LinkedIn",
          "facebook": "Facebook", "x": "X", "discord": "Discord", "gmail": "Gmail"}
REPLY_WORDS = ("replied to you", "replied to your", "mentioned you", "tagged you", "odgovorio",
               "odgovorila", "spomenuo", "spomenula", "oznacio", "oznacila")
MESSAGE_WORDS = ("poslao vam je poruku", "poslala vam je poruku", "poslao ti je poruku", "poslala ti je poruku",
                 "nova poruka", "sent you a message", "messaged you", "sent a message", "new message",
                 "direct message", "sent you a direct")
PASSIVE_WORDS = ("liked", "started following", "followed you", "commented", "viewed your", "birthday",
                 "sviđa", "zapratio", "zapratila", "komentar", "pogledao", "rođendan", "congratulate")
RE_PROMO = re.compile(r"% off\b|\b(?:(?:on|flash|big|summer|winter|final|mega) sale|sale (?:ends|starts|now|is on)"
                      r"|discounts?|offers?|promo\w*|newsletters?|unsubscribe|coupons?"
                      r"|popust\w*|akcija|ponuda|kupon\w*|odjava|reklam\w*)\b")
ANSWER_APPS = {"email": "gmail", "messenger": "facebook"}
GROUP_BODY = re.compile(r"^[^\s:][^:\n]{0,40}: \S")

Sink = Callable[[str, bool], None]

_lock = threading.RLock()
_sink: Sink | None = None
_spoken: list[float] = []
LAST: dict = {"time": "", "result": "", "seen": 0, "kept": 0}


def bind(sink: Sink | None) -> None:
    global _sink
    _sink = sink


def _now() -> datetime:
    return datetime.now().astimezone().replace(microsecond=0)


def fold(text: str) -> str:
    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", plain.lower()).strip()


def _read_all() -> list[dict]:
    try:
        lines = CACHE.read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    items = []
    for line in lines:
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict) and isinstance(item.get("time"), str):
            items.append(item)
    return items


def _fresh(items: list[dict], now: datetime) -> list[dict]:
    kept = []
    for item in items:
        try:
            when = datetime.fromisoformat(item["time"])
        except ValueError:
            continue
        if when.tzinfo is None:
            when = when.astimezone()
        if now - when <= KEEP:
            kept.append(item)
    return kept


def _write_all(items: list[dict]) -> None:
    try:
        CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = CACHE.with_name(CACHE.name + ".tmp")
        tmp.write_text("".join(json.dumps(i, ensure_ascii=False) + "\n" for i in items), encoding="utf-8")
        tmp.replace(CACHE)
    except OSError:
        pass


def load(now: datetime | None = None) -> list[dict]:
    moment = now or _now()
    with _lock:
        items = _read_all()
        kept = _fresh(items, moment)
        if len(kept) != len(items):
            _write_all(kept)
        return kept


def _app_of(app_id: str, app_name: str, text: str) -> str:
    haystack = fold(f"{app_id} {app_name}")
    for key, names in APPS.items():
        if not any(n in haystack for n in names):
            continue
        if key == "browser":
            blob = fold(text)
            for site, marks in SITES.items():
                if any(m in blob for m in marks):
                    return site
            return ""
        return key
    return ""


def _kind(app: str, title: str, body: str) -> str:
    blob = fold(f"{title} {body}")
    if RE_PROMO.search(fold(body)):
        return "promo"
    if app == "whatsapp":
        if GROUP_BODY.match(body.strip()) or re.search(r"\b\d+ (new )?(messages|poruka|poruke)\b", blob):
            return "group"
        return "dm"
    if app == "discord" and not re.search(r"\(#.+\)\s*$", title.strip()):
        return "dm"         # a server message is titled "Name (#channel, category)"
    if app == "gmail":
        return "dm"
    if any(w in blob for w in REPLY_WORDS):
        return "dm"
    if any(w in blob for w in PASSIVE_WORDS):
        return "other"
    if any(w in blob for w in MESSAGE_WORDS):
        return "dm"
    return "other"


def _entry(raw: dict) -> dict | None:
    title = str(raw.get("title") or "").strip()
    body = str(raw.get("body") or "").strip()
    app = _app_of(str(raw.get("app_id") or ""), str(raw.get("app_name") or ""), f"{title} {body}")
    if not app:
        return None
    when = raw.get("time")
    if not isinstance(when, datetime):
        return None
    if when.tzinfo is None:
        when = when.astimezone()
    return {
        "key": str(raw.get("id") or f"{app}|{title}|{body[:40]}|{when.isoformat()}"),
        "app": app,
        "who": names.display_name(title, WHO_LIMIT),
        "text": " ".join(body.split())[:TEXT_LIMIT],
        "time": when.isoformat(),
        "kind": _kind(app, title, body),
        "answered": False,
    }


def _access_name(status) -> str:
    name = str(getattr(status, "name", status)).upper()
    if "ALLOWED" in name:
        return "allowed"
    if "DENIED" in name:
        return "denied"
    return "unspecified"


def _run(coro):
    return asyncio.run(coro)


def _access() -> str:
    from winrt.windows.ui.notifications.management import UserNotificationListener

    async def go():
        return await UserNotificationListener.current.request_access_async()

    return _access_name(_run(go()))


def _raw() -> list[dict]:
    from winrt.windows.ui.notifications import NotificationKinds
    from winrt.windows.ui.notifications.management import UserNotificationListener

    async def go():
        return await UserNotificationListener.current.get_notifications_async(NotificationKinds.TOAST)

    found = []
    for item in _run(go()):
        try:
            info = item.app_info
            texts = []
            for binding in item.notification.visual.bindings:
                texts.extend(t.text for t in binding.get_text_elements())
            found.append({
                "id": f"{info.app_user_model_id}|{item.id}",
                "app_id": info.app_user_model_id,
                "app_name": info.display_info.display_name,
                "title": texts[0] if texts else "",
                "body": " ".join(texts[1:]),
                "time": item.creation_time,
            })
        except Exception as exc:
            log.warning("notification skipped: %s", exc)
            continue
    return found


def available() -> bool:
    return sys.platform == "win32"


def check_access() -> str:
    if not available():
        return "unavailable"
    try:
        return _access()
    except Exception as exc:
        log.error("notification access check failed: %s", exc)
        return "unavailable"


def _speak_ok(now_ts: float) -> bool:
    _spoken[:] = [t for t in _spoken if now_ts - t < 3600.0]
    if len(_spoken) >= SPEAK_PER_HOUR:
        return False
    return not _spoken or now_ts - _spoken[-1] >= SPEAK_GAP


def _announce(entry: dict, now_ts: float) -> None:
    sink = _sink
    if sink is None:
        return
    speak = _speak_ok(now_ts)
    if speak:
        _spoken.append(now_ts)
    label = LABELS.get(entry["app"], entry["app"])
    line = f"Nova poruka, {label}, od {names.display_name(entry['who'])}: {entry['text']}" if entry["who"] else f"Nova poruka, {label}"
    try:
        sink(line, speak)
    except Exception:
        pass


def _note(moment: datetime, result: str, seen: int = 0, kept: int = 0) -> str:
    LAST.update(time=moment.isoformat(), result=result, seen=seen, kept=kept)
    return result


def poll(now: datetime | None = None, now_ts: float | None = None) -> str:
    moment = now or _now()
    stamp = time.time() if now_ts is None else now_ts
    status = check_access()
    if status == "denied":
        return _note(moment, DENIED)
    if status != "allowed":
        return _note(moment, UNAVAILABLE if status == "unavailable" else DENIED)
    try:
        raws = _raw()
    except Exception as exc:
        log.error("notification read failed: %s", exc)
        return _note(moment, UNAVAILABLE)
    with _lock:
        items = _fresh(_read_all(), moment)
        seen = {i["key"] for i in items}
        fresh = []
        for raw in raws:
            entry = _entry(raw)
            if entry is None or entry["key"] in seen:
                continue
            if _old(entry, moment):
                continue
            seen.add(entry["key"])
            items.append(entry)
            fresh.append(entry)
        _write_all(items)
    for entry in fresh:
        if entry["kind"] == "dm":
            _announce(entry, stamp)
    return _note(moment, f"ok:{len(fresh)}", len(raws), len(fresh))


def _old(entry: dict, now: datetime) -> bool:
    try:
        return now - datetime.fromisoformat(entry["time"]) > KEEP
    except ValueError:
        return True


def recent(limit: int = 20, now: datetime | None = None) -> list[dict]:
    items = load(now)
    items.sort(key=lambda i: i["time"], reverse=True)
    return items[:limit]


def unanswered(now: datetime | None = None) -> list[dict]:
    return [i for i in load(now) if i.get("kind") == "dm" and not i.get("answered")]


def mark_answered(who: str, now: datetime | None = None, app: str = "") -> int:
    target = set(re.findall(r"[a-z0-9]+", fold(who)))
    app = ANSWER_APPS.get(app, app)
    if not target:
        return 0
    with _lock:
        items = _fresh(_read_all(), now or _now())
        count = 0
        for item in items:
            name = set(re.findall(r"[a-z0-9]+", fold(item.get("who", ""))))
            if app and item.get("app") != app:
                continue
            if item.get("kind") == "dm" and not item.get("answered") and name and (target <= name or name <= target):
                item["answered"] = True
                count += 1
        if count:
            _write_all(items)
    return count


def summary(limit: int = 10, now: datetime | None = None) -> str:
    items = [i for i in recent(60, now) if i.get("kind") == "dm"][:limit]
    if not items:
        return "Nema novih poruka u poslednja 24 sata, ser."
    lines = []
    for item in items:
        when = datetime.fromisoformat(item["time"]).astimezone().strftime("%H:%M")
        mark = "" if not item.get("answered") else " (odgovoreno)"
        lines.append(f"{when} {item['app']} {names.display_name(item['who'])}: {item['text']}{mark}")
    return "\n".join(lines)

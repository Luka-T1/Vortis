from __future__ import annotations

import hashlib
import html
import json
import os
import re
import secrets
import threading
import time
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote, urlsplit

from core import send_guard, social_publish

HOME = Path.home() / ".vortis"
PATH = HOME / "social_queue.json"
RATE_PATH = HOME / "social_rate.json"
SLOTS_PATH = HOME / "social_slots.json"

SLOTS_ENV = "VORTIS_SOCIAL_SLOTS"
DEFAULT_SLOTS = ("12:30", "19:30")
SLOT_WINDOW = timedelta(hours=2)

RATE_LIMIT = 10
RATE_WINDOW = 3600.0
TOKEN_TTL = 1800.0
MAX_ITEMS = 200
MAX_SEEN = 2000
URL_LIMIT = 500
COMPOSE_LIMIT = 7500
MEDIA_LIMIT = 500
PLAN_LIMIT = timedelta(days=366)

ACTIVE = ("pending", "edited")
STATES = ("pending", "edited", "discarded", "opened", "publishing", "published", "unsure")
DONE = ("published", "opened", "unsure", "publishing")
KINDS = ("post", "reply")

PLATFORMS = {
    "linkedin": {"label": "LinkedIn", "hosts": ("linkedin.com",), "limit": 3000},
    "x": {"label": "X", "hosts": ("x.com", "twitter.com"), "limit": 280},
    "instagram": {"label": "Instagram", "hosts": ("instagram.com",), "limit": 2200},
    "facebook": {"label": "Facebook", "hosts": ("facebook.com",), "limit": 5000},
    "github": {"label": "GitHub", "hosts": ("github.com",), "limit": 4000},
}
ALIASES = {"twitter": "x", "li": "linkedin", "insta": "instagram", "ig": "instagram",
           "fb": "facebook", "gh": "github"}

ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:\-]{0,79}")
BIDI = dict.fromkeys(map(ord, "‎‏‪‫‬‭‮⁦⁧⁨⁩﻿"))

NOTE = "Samo priprema nacrta: ništa se ne objavljuje bez tvog klika, ni kad dođe planirano vreme."

_lock = threading.RLock()
_tokens: dict[str, dict] = {}
_shown_mem: set[str] = set()


def platform_of(value) -> str:
    key = " ".join(str(value or "").lower().split())
    key = ALIASES.get(key, key)
    if key not in PLATFORMS:
        raise ValueError(f"unknown platform: {str(value)[:30]!r}")
    return key


def clean_text(value, limit: int) -> str:
    if not isinstance(value, str):
        raise ValueError("text must be a string")
    text = value.replace("\r\n", "\n").replace("\r", "\n").translate(BIDI)
    text = "".join(ch for ch in text if ch in "\n\t" or unicodedata.category(ch) not in ("Cc", "Cs", "Co"))
    text = text.strip()
    if not text:
        raise ValueError("text is empty")
    if len(text) > limit:
        raise ValueError(f"text is {len(text)} characters, the limit is {limit}")
    return text


def valid_target(url, platform: str) -> str:
    if not isinstance(url, str) or not url.strip():
        raise ValueError("target is empty")
    text = url.strip()
    if len(text) > URL_LIMIT or "\\" in text or any(ch.isspace() or ord(ch) < 32 or ord(ch) > 126 for ch in text):
        raise ValueError("target contains forbidden characters")
    host_check(text, platform)
    return text


def host_check(text: str, platform: str) -> None:
    try:
        parts = urlsplit(text)
        port = parts.port
    except ValueError:
        raise ValueError("target is not a valid URL") from None
    if parts.scheme != "https":
        raise ValueError("target must be https")
    if "@" in parts.netloc or parts.username is not None or parts.password is not None:
        raise ValueError("target must not carry credentials")
    if port not in (None, 443):
        raise ValueError("target must use the default port")
    host = (parts.hostname or "").lower()
    if not host or host.endswith(".") or ".." in host:
        raise ValueError("target has no usable host")
    if not any(host == h or host.endswith("." + h) for h in PLATFORMS[platform]["hosts"]):
        raise ValueError(f"target is not on {PLATFORMS[platform]['label']}")


def valid_media(value) -> str:
    if value in (None, ""):
        return ""
    if not isinstance(value, str) or len(value) > MEDIA_LIMIT or any(ord(ch) < 32 for ch in value):
        raise ValueError("media path is not valid")
    if re.match(r"^[A-Za-z][A-Za-z0-9+.\-]*://", value) or value.startswith(("\\\\", "//")):
        raise ValueError("media must be a local file path")
    return value.strip()


def parse_item(meta: dict, body: str = "") -> dict:
    if not isinstance(meta, dict):
        raise ValueError("social_draft needs front matter")
    platform = platform_of(meta.get("platform"))
    kind = str(meta.get("kind") or "post").strip().lower()
    if kind not in KINDS:
        raise ValueError(f"kind must be post or reply, not {kind[:20]!r}")
    raw = meta.get("text") if isinstance(meta.get("text"), str) and meta.get("text").strip() else body
    text = clean_text(raw, PLATFORMS[platform]["limit"])
    target = valid_target(meta.get("target"), platform) if meta.get("target") not in (None, "") else ""
    if kind == "reply" and not target:
        raise ValueError("a reply needs a target URL")
    media = valid_media(meta.get("media"))
    raw_id = meta.get("id")
    if raw_id in (None, ""):
        digest = hashlib.sha1(f"{platform}|{kind}|{target}|{text}".encode("utf-8")).hexdigest()[:12]
        item_id = f"sd-{digest}"
    else:
        item_id = str(raw_id).strip()
        if not ID_RE.fullmatch(item_id):
            raise ValueError("id has forbidden characters")
    return {"id": item_id, "platform": platform, "kind": kind, "text": text, "target": target, "media": media}


def _empty() -> dict:
    return {"items": [], "seen": []}


def _load() -> dict:
    try:
        raw = PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        return _empty()
    except OSError:
        raise
    try:
        data = json.loads(raw)
    except ValueError:
        try:
            os.replace(PATH, PATH.with_suffix(".corrupt"))
        except OSError:
            pass
        return _empty()
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        return _empty()
    data["seen"] = [s for s in data.get("seen", []) if isinstance(s, str)]
    data["items"] = [i for i in data["items"] if isinstance(i, dict) and ID_RE.fullmatch(str(i.get("id", "")))
                     and i.get("platform") in PLATFORMS and i.get("state") in STATES]
    return data


def _write_atomic(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


def _save(data: dict) -> None:
    items = data["items"]
    if len(items) > MAX_ITEMS:
        done = [i for i in items if i["state"] not in ACTIVE]
        drop = {i["id"] for i in done[: len(items) - MAX_ITEMS]}
        data["items"] = [i for i in items if i["id"] not in drop]
    data["seen"] = data["seen"][-MAX_SEEN:]
    _write_atomic(PATH, data)


def ingest(meta: dict, body: str = "", now: float | None = None) -> dict | None:
    fields = parse_item(meta, body)
    stamp = time.time() if now is None else now
    with _lock:
        data = _load()
        if fields["id"] in data["seen"] or any(i["id"] == fields["id"] for i in data["items"]):
            return None
        item = dict(fields, state="pending", rev=1, created=stamp, updated=stamp)
        data["items"].append(item)
        data["seen"].append(item["id"])
        _save(data)
        return dict(item)


def create(platforms, text, kind: str = "post", target: str = "", when: str = "") -> list[dict]:
    """New drafts, one per network, from the user's own request. All or none are added."""
    names = platforms if isinstance(platforms, (list, tuple)) else re.split(r"[,;/&+]| i | and ", str(platforms or ""))
    wanted = list(dict.fromkeys(platform_of(n) for n in names if str(n).strip()))
    if not wanted:
        raise ValueError("no platform was given")
    due = parse_when(when) if when else 0.0
    parsed = []
    for name in wanted:
        try:
            parsed.append(parse_item({"platform": name, "kind": kind, "text": text, "target": target}))
        except ValueError as exc:
            raise ValueError(f"{PLATFORMS[name]['label']}: {exc}") from None
    out = []
    with _lock:
        for fields in parsed:
            same = next((i for i in list_items() if all(i.get(k) == fields[k] for k in
                                                        ("platform", "kind", "target", "text"))), None)
            item = same or ingest(dict(fields, id="vd-" + secrets.token_hex(6)))
            out.append((_patch(item["id"], due=due, reminded=False) or item) if due else item)
    return out


def parse_when(value, now: datetime | None = None) -> float:
    moment = now or datetime.now().astimezone()
    try:
        when = datetime.fromisoformat(str(value or "").strip())
    except ValueError:
        raise ValueError("time must look like 2026-12-27T18:00") from None
    when = when.astimezone() if when.tzinfo is None else when
    if when <= moment:
        raise ValueError("that time has already passed")
    if when > moment + PLAN_LIMIT:
        raise ValueError("that time is more than a year away")
    return when.timestamp()


def schedule(ref, when: str = "") -> dict:
    """Plan when to be reminded of a draft; an empty time removes the plan. Never publishes."""
    item = resolve(ref)
    if item is None:
        raise ValueError("no such draft")
    changed = _patch(item["id"], due=parse_when(when) if when else 0.0, reminded=False)
    if changed is None:
        raise ValueError("no such draft")
    return changed


def when_text(stamp) -> str:
    return datetime.fromtimestamp(float(stamp)).strftime("%d.%m. u %H:%M")


def history(limit: int = 15) -> list[dict]:
    """What left the queue, newest first; discarded drafts are left out."""
    done = [i for i in all_items() if i["state"] in DONE]
    return sorted(done, key=lambda i: i["updated"], reverse=True)[:limit]


def all_items() -> list[dict]:
    with _lock:
        try:
            return [dict(i) for i in _load()["items"]]
        except OSError:
            return []


def list_items(states=ACTIVE) -> list[dict]:
    return sorted((i for i in all_items() if i["state"] in states), key=lambda i: (i["created"], i["id"]))


def find(item_id) -> dict | None:
    return next((i for i in list_items() if i["id"] == str(item_id or "")), None)


def resolve(ref) -> dict | None:
    items = list_items()
    text = str(ref if ref is not None else "").strip()
    if text.isdigit() and 1 <= int(text) <= len(items):
        return items[int(text) - 1]
    for item in items:
        if item["id"] == text:
            return item
    return None


def _mutate(item_id: str, change) -> dict | None:
    with _lock:
        data = _load()
        for item in data["items"]:
            if item["id"] == item_id and item["state"] in ACTIVE:
                change(item)
                item["rev"] = int(item.get("rev", 1)) + 1
                item["updated"] = time.time()
                _save(data)
                _drop_tokens(item_id)
                return dict(item)
    return None


def _patch(item_id: str, **fields) -> dict | None:
    """Change fields that are not part of what is published; the button stays valid."""
    with _lock:
        data = _load()
        for item in data["items"]:
            if item["id"] == item_id:
                item.update(fields)
                _save(data)
                return dict(item)
    return None


def edit(ref, text) -> dict:
    item = resolve(ref)
    if item is None:
        raise ValueError("no such draft")
    cleaned = clean_text(text, PLATFORMS[item["platform"]]["limit"])
    changed = _mutate(item["id"], lambda i: i.update(text=cleaned, state="edited"))
    if changed is None:
        raise ValueError("no such draft")
    return changed


def discard(ref) -> dict:
    item = resolve(ref)
    if item is None:
        raise ValueError("no such draft")
    changed = _mutate(item["id"], lambda i: i.update(state="discarded"))
    if changed is None:
        raise ValueError("no such draft")
    return changed


def text_hash(item: dict) -> str:
    raw = f"{item['id']}\n{item['platform']}\n{item.get('target', '')}\n{item['text']}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _drop_tokens(item_id: str) -> None:
    with _lock:
        for key in [k for k, v in _tokens.items() if v["id"] == item_id]:
            _tokens.pop(key, None)


def issue_token(item: dict, now: float | None = None) -> str:
    stamp = time.time() if now is None else now
    with _lock:
        for key in [k for k, v in _tokens.items() if v["exp"] <= stamp or v["id"] == item["id"]]:
            _tokens.pop(key, None)
        token = secrets.token_urlsafe(18)
        _tokens[token] = {"id": item["id"], "hash": text_hash(item), "exp": stamp + TOKEN_TTL}
        return token


def _token_ok(token, item: dict, now: float) -> bool:
    entry = _tokens.get(str(token or ""))
    return bool(entry and entry["id"] == item["id"] and entry["hash"] == text_hash(item) and entry["exp"] > now)


def _read_rate() -> tuple[dict, bool]:
    try:
        raw = RATE_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {}, True
    except OSError:
        return {}, False
    try:
        data = json.loads(raw)
    except ValueError:
        return {}, False
    return (data, True) if isinstance(data, dict) else ({}, False)


def _recent(data: dict, platform: str, now: float) -> list[float]:
    stamps = data.get(platform, [])
    if not isinstance(stamps, list):
        return []
    return [t for t in stamps if isinstance(t, (int, float)) and not isinstance(t, bool) and 0 <= now - t < RATE_WINDOW]


def rate_block(platform: str, now: float | None = None) -> str:
    stamp = time.time() if now is None else now
    data, ok = _read_rate()
    if not ok:
        return "brojač objava je nečitljiv ili oštećen (social_rate.json), pa iz opreza ništa ne otvaram"
    if len(_recent(data, platform, stamp)) >= RATE_LIMIT:
        return f"limit od {RATE_LIMIT} objava na sat za {PLATFORMS[platform]['label']} je potrošen"
    return ""


def _record(platform: str, now: float) -> bool:
    data, ok = _read_rate()
    if not ok:
        return False
    data[platform] = _recent(data, platform, now) + [now]
    try:
        _write_atomic(RATE_PATH, data)
    except OSError:
        return False
    return True


def compose_url(item: dict) -> tuple[str, bool]:
    """The page to open, and whether the text must also go to the clipboard."""
    platform, text, target = item["platform"], item["text"], item.get("target", "")
    url, copy = "", True
    if platform == "x":
        if item["kind"] == "reply" and target:
            match = re.search(r"/status/(\d+)", target)
            if match:
                url = f"https://x.com/intent/post?text={quote(text, safe='')}&in_reply_to={match.group(1)}"
                copy = False
            else:
                url = target
        else:
            url, copy = f"https://x.com/intent/post?text={quote(text, safe='')}", False
    elif platform == "linkedin":
        if item["kind"] == "reply" and target:
            url = target
        else:
            url, copy = f"https://www.linkedin.com/feed/?shareActive=true&text={quote(text, safe='')}", False
    elif platform == "github":
        repo = re.fullmatch(r"https://(?:www\.)?github\.com/([^/?#]+)/([^/?#]+)/?", target or "")
        if repo and item["kind"] == "post":
            title = text.split("\n", 1)[0][:80]
            url = (f"https://github.com/{repo.group(1)}/{repo.group(2)}/issues/new"
                   f"?title={quote(title, safe='')}&body={quote(text, safe='')}")
            copy = False
        else:
            url = target or "https://github.com/"
    elif platform == "facebook":
        if target and item["kind"] == "post":
            url = f"https://www.facebook.com/sharer/sharer.php?u={quote(target, safe='')}&quote={quote(text, safe='')}"
            copy = False
        else:
            url = target or "https://www.facebook.com/"
    else:
        url = target or "https://www.instagram.com/"
    if len(url) > COMPOSE_LIMIT:
        url, copy = (target or {"x": "https://x.com/home", "linkedin": "https://www.linkedin.com/feed/",
                                "github": "https://github.com/", "facebook": "https://www.facebook.com/",
                                "instagram": "https://www.instagram.com/"}[platform]), True
    return url, copy


def _real_open(url: str) -> None:
    if send_guard.under_test():
        raise send_guard.SendBlocked("the real browser is disabled while tests run")
    import webbrowser

    webbrowser.open(url, new=2)


def _real_copy(text: str) -> None:
    if send_guard.under_test():
        raise send_guard.SendBlocked("the real clipboard is disabled while tests run")
    import pyperclip

    pyperclip.copy(text)


def _result(ok: bool, message: str, **extra) -> dict:
    return dict({"ok": ok, "message": message}, **extra)


def _gate(item_id, token, source, stamp: float, direct: bool = False) -> tuple[dict | None, str]:
    """The checks every click goes through: (draft, "") or (None, why nothing happens)."""
    if source not in (None, "", "local"):
        return None, "Objava se pokreće samo klikom na ovom računaru, ništa nije otvoreno."
    item = next((i for i in all_items() if i["id"] == str(item_id or "") and i["state"] in ACTIVE), None)
    if item is None:
        return None, "Taj nacrt više ne postoji ili je već obrađen, ništa nije otvoreno."
    if not _token_ok(token, item, stamp):
        return None, ("Dugme je zastarelo (tekst je izmenjen ili je dugme već iskorišćeno), "
                      "ništa nije otvoreno. Prikaži paket ponovo.")
    if direct and send_guard.social_reason(item["platform"]):
        return None, (f"Objava na {PLATFORMS[item['platform']]['label']} je isključena "
                      f"({send_guard.SOCIAL_FLAG}), ništa nije objavljeno.")
    if not direct and send_guard.switch_reason():
        return None, f"Slanje je isključeno ({send_guard.FLAG} nije 1), ništa nije otvoreno."
    return item, ""


def publish_item(item_id, token, source=None, now: float | None = None, sender=None) -> dict:
    """Publish the draft on this card through the network's API. One click, one attempt."""
    stamp = time.time() if now is None else now
    with _lock:
        item, refusal = _gate(item_id, token, source, stamp, direct=True)
        if item is None:
            return _result(False, refusal)
        platform, label = item["platform"], PLATFORMS[item["platform"]]["label"]
        if not social_publish.ready(item):
            return _result(False, f"{label} nije povezan za ovaj nacrt, ništa nije objavljeno. Otvori stranicu.")
        blocked = rate_block(platform, stamp)
        if blocked:
            return _result(False, f"Ništa nije objavljeno: {blocked}.")
        if not _record(platform, stamp):
            return _result(False, "Brojač objava se ne može upisati, ništa nije objavljeno.")
        # Out of the queue before the request leaves: a second click, or a restart
        # in the middle, must not publish the same post twice.
        try:
            _mutate(item["id"], lambda i: i.update(state="publishing"))
        except OSError:
            return _result(False, "Red nacrta se ne može upisati, ništa nije objavljeno.")
    state, link = "unsure", ""
    try:
        link = social_publish.publish(item, sender)
        state = "published"
        result = _result(True, f"Objavljeno: {label}.", url=link)
    except social_publish.NotSent as exc:
        state = item["state"]
        result = _result(False, f"Nije objavljeno: {exc}. Nacrt je ostao na čekanju.")
    except Exception as exc:
        result = _result(False, f"Ishod objave nije poznat ({type(exc).__name__}). Proveri {label} pre novog "
                                "pokušaja, objava je možda već javna.")
    try:
        _patch(item["id"], state=state, link=link, updated=stamp)
    except OSError:
        result["message"] += " Stanje nacrta nije upisano."
    return result


def open_item(item_id, token, source=None, now: float | None = None, opener=None, clipboard=None) -> dict:
    stamp = time.time() if now is None else now
    with _lock:
        item, refusal = _gate(item_id, token, source, stamp)
        if item is None:
            return _result(False, refusal)
        platform = item["platform"]
        real = opener is None
        if real and send_guard.under_test():
            return _result(False, "Pravi pretraživač je blokiran dok traju testovi, ništa nije otvoreno.")
        blocked = rate_block(platform, stamp)
        if blocked:
            return _result(False, f"Ništa nije otvoreno: {blocked}.")
        url, copy = compose_url(item)
        try:
            host_check(url, platform)
        except ValueError:
            return _result(False, "Adresa za objavu nije prošla proveru, ništa nije otvoreno.")
        if not _record(platform, stamp):
            return _result(False, "Brojač objava se ne može upisati, ništa nije otvoreno.")
        try:
            if copy:
                (clipboard or _real_copy)(item["text"])
            (opener or _real_open)(url)
        except Exception as exc:
            return _result(False, f"Otvaranje nije uspelo ({type(exc).__name__}), ništa nije objavljeno.")
        _tokens.pop(str(token), None)
        _mutate(item["id"], lambda i: i.update(state="opened", opened=stamp))
        extra = " Tekst je kopiran, nalepi ga i sam objavi." if copy else " Završni klik je tvoj."
        return _result(True, f"Otvorena je stranica za {PLATFORMS[platform]['label']}.{extra}", url=url)


def _spaced(text: str) -> str:
    return html.escape(text, quote=True).replace("\n", "<br>")


def render_package(notice: str = "") -> tuple[str, str]:
    items = list_items()
    parts = []
    if notice:
        parts.append(f'<p style="color:#ffb84d"><strong>{_spaced(notice)}</strong></p>')
    if not items:
        parts.append("<p>Nema nacrta objava na čekanju.</p>")
    btn = ("style=\"all:unset;cursor:pointer;margin-right:10px;padding:5px 14px;"
           "border:1px solid rgba(89,225,255,.55);font:600 12px 'Chakra Petch',sans-serif;"
           "letter-spacing:.14em;color:#c9d6e2\"")
    lines = []
    for number, item in enumerate(items, 1):
        label = PLATFORMS[item["platform"]]["label"]
        kind = "odgovor" if item["kind"] == "reply" else "objava"
        token = issue_token(item)
        iid = html.escape(item["id"], quote=True)
        target = f'<p><em>Cilj: {html.escape(item["target"])}</em></p>' if item.get("target") else ""
        media = f'<p><em>Medij: {html.escape(os.path.basename(item["media"]))} (nije priložen)</em></p>' if item.get("media") else ""
        mark = " (izmenjeno)" if item["state"] == "edited" else ""
        plan = f'<p><em>Planirano: {when_text(item["due"])}</em></p>' if item.get("due") else ""
        direct, cost, page = "", "", "Objavi"
        if social_publish.ready(item):
            page = "Otvori stranicu"
            direct = (f'<button {btn} data-sq="publish" data-id="{iid}" '
                      f'data-token="{html.escape(token, quote=True)}">Objavi direktno</button>')
            if item["platform"] in social_publish.COST:
                cost = f"<p><em>{html.escape(social_publish.COST[item['platform']])}</em></p>"
        parts.append(
            f'<div data-sq-item="{iid}"><h3>{number}. {html.escape(label)} - {kind}{mark}</h3>'
            f"<p>{_spaced(item['text'])}</p>{target}{media}{plan}{cost}"
            f'<p>{direct}<button {btn} data-sq="edit" data-id="{iid}">Izmeni</button>'
            f'<button {btn} data-sq="discard" data-id="{iid}">Odbaci</button>'
            f'<button {btn} data-sq="open" data-id="{iid}" data-token="{html.escape(token, quote=True)}">{page}</button></p></div>')
        lines.append(f"{number}. {label}: {item['text'][:120]}")
    parts.append(f"<p><em>{html.escape(NOTE)}</em></p>")
    return "".join(parts), "\n".join(lines)


def render_history() -> tuple[str, str]:
    names = {"published": "objavljeno", "opened": "otvorena stranica (objava nije potvrđena)",
             "unsure": "ishod nije poznat, proveri na mreži", "publishing": "ishod nije poznat, proveri na mreži"}
    parts, lines = [], []
    for item in history():
        label = PLATFORMS[item["platform"]]["label"]
        head = f"{when_text(item['updated'])} {label}: {names[item['state']]}"
        link = ""
        try:
            if item.get("link"):
                host_check(item["link"], item["platform"])
                link = f' <a href="{html.escape(item["link"], quote=True)}">Pogledaj</a>'
        except ValueError:
            pass
        parts.append(f"<h3>{html.escape(head)}</h3><p>{_spaced(item['text'][:300])}{link}</p>")
        lines.append(head)
    return "".join(parts) or "<p>Još ništa nije objavljeno.</p>", "\n".join(lines)


def show_history(show=None) -> bool:
    body, text = render_history()
    try:
        (show or _show_default)(body, text)
    except Exception:
        return False
    return True


def handle_click(payload: dict, now: float | None = None, opener=None, clipboard=None, sender=None) -> dict:
    if not isinstance(payload, dict):
        return _result(False, "Neispravan zahtev.")
    op = str(payload.get("op") or "")
    item_id = str(payload.get("id") or "")
    if op == "open":
        return open_item(item_id, payload.get("token"), payload.get("source"), now, opener, clipboard)
    if op == "publish":
        return publish_item(item_id, payload.get("token"), payload.get("source"), now, sender)
    item = find(item_id)
    if item is None:
        return _result(False, "Taj nacrt više ne postoji.")
    number = list_items().index(item) + 1
    if op == "discard":
        discard(item["id"])
        return _result(True, "Nacrt je odbačen.")
    if op == "edit":
        return _result(True, f"Za izmenu reci: izmeni objavu {number} i novi tekst. Posle izmene treba nov klik na Objavi.")
    return _result(False, "Nepoznata radnja.")


def slot_times(slots=None) -> list[str]:
    raw = slots if slots is not None else os.environ.get(SLOTS_ENV, "")
    if isinstance(raw, str):
        raw = [p for p in re.split(r"[,; ]+", raw) if p]
    out = []
    for value in raw or DEFAULT_SLOTS:
        match = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(value).strip())
        if match:
            out.append(f"{int(match.group(1)):02d}:{match.group(2)}")
    return sorted(set(out))[:2] or list(DEFAULT_SLOTS)


def _shown() -> list[str]:
    try:
        data = json.loads(SLOTS_PATH.read_text(encoding="utf-8"))
        return [s for s in data.get("shown", []) if isinstance(s, str)]
    except (OSError, ValueError, AttributeError):
        return []


def due_slot(now: datetime | None = None, slots=None) -> str:
    moment = now or datetime.now().astimezone()
    shown = _shown() + list(_shown_mem)
    for clock in slot_times(slots):
        hour, minute = map(int, clock.split(":"))
        start = moment.replace(hour=hour, minute=minute, second=0, microsecond=0)
        key = f"{moment.date().isoformat()}|{clock}"
        if start <= moment < start + SLOT_WINDOW and key not in shown:
            return key
    return ""


def _show_default(html_text: str, text: str) -> None:
    from gui import web_hud

    web_hud.show_doc("Nacrti objava", tag="OBJAVE", html=html_text, text=text[:4000], keep=True)


def show_package(show=None, notice: str = "") -> bool:
    body, text = render_package(notice)
    try:
        (show or _show_default)(body, text)
    except Exception:
        return False
    return True


def tick(now: datetime | None = None, show=None, slots=None) -> bool:
    stamp = now.timestamp() if now else time.time()
    items = list_items()
    ripe = [i for i in items if i.get("due") and i["due"] <= stamp and not i.get("reminded")]
    if ripe:
        numbers = ", ".join(str(items.index(i) + 1) for i in ripe)
        if not show_package(show, f"Vreme je za objavu: nacrt {numbers}. Objavljuje se tek tvojim klikom."):
            return False
        for item in ripe:
            _patch(item["id"], reminded=True)
        return True
    key = due_slot(now, slots)
    if not key or all(i.get("due", 0) > stamp for i in items):
        return False
    if not show_package(show):
        return False
    _shown_mem.add(key)
    with _lock:
        shown = _shown()[-40:] + [key]
        try:
            _write_atomic(SLOTS_PATH, {"shown": shown})
        except OSError:
            pass
    return True

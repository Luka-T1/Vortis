"""Daily hackathon radar matched to the AID project.

Open hackathons come from Devpost and Devfolio. Each one is scored against the
AID profile (~/.vortis/aid_profile.md, created on first run and meant to be
edited): theme fit, prize, whether it can be done from Belgrade, and how much
time is left. Results go to ~/.vortis/hackathons.json and to the HUD.
"""
from __future__ import annotations

import json
import math
import re
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional

BASE = Path.home() / ".vortis"
PROFILE = BASE / "aid_profile.md"
STORE = BASE / "hackathons.json"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) VortisRadar/1.0"
DEVPOST = "https://devpost.com/api/hackathons?status[]=open&status[]=upcoming&order_by=deadline&per_page=60&page={page}"
DEVFOLIO = "https://api.devfolio.co/api/search/hackathons"

DEFAULT_PROFILE = """# AID profil za radar hakatona

AID je Windows desktop aplikacija (Electron) u kojoj tim AI modela na grafu gradi softver:
vođa, specijalisti i izvršioci, svaki na svom modelu (Claude, GPT, Gemini, lokalni preko Ollame).
Bezbednost: odobrenja komandi, worktree po izvršiocu, plan sa procenom troška pre rada.

## Ključne reči (reč: težina)
multi-agent: 10
agents: 9
agentic: 9
ai agent: 9
orchestration: 9
developer tools: 8
devtools: 8
code generation: 8
coding: 6
llm: 7
claude: 7
anthropic: 7
openai: 5
gemini: 5
local model: 6
ollama: 6
open source: 5
productivity: 5
automation: 6
enterprise: 4
industrial: 6
plc: 6
desktop: 4
windows: 4
machine learning/ai: 6
artificial intelligence: 5
ai: 4

## Lokacija
online, beograd, belgrade, serbia, srbija, europe, evropa, remote, virtual, worldwide

## Isključi
high school, university students only, invite only
"""


@dataclass
class Hackathon:
    id: str
    source: str
    title: str
    url: str
    organizer: str = ""
    themes: list = field(default_factory=list)
    location: str = ""
    online: bool = False
    prize_usd: float = 0.0
    deadline: Optional[float] = None
    dates: str = ""
    registrations: int = 0
    text: str = ""
    score: int = 0
    reasons: list = field(default_factory=list)
    new: bool = False


@dataclass
class Profile:
    keywords: dict
    places: list
    exclude: list

    @classmethod
    def load(cls, path: Path = PROFILE) -> "Profile":
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(DEFAULT_PROFILE, encoding="utf-8")
        return cls.parse(path.read_text(encoding="utf-8"))

    @classmethod
    def parse(cls, text: str) -> "Profile":
        section, kw, places, exclude = "", {}, [], []
        for raw in text.splitlines():
            line = raw.strip()
            if line.startswith("#"):
                section = line.lower()
                continue
            if not line:
                continue
            if "ključne" in section or "keywords" in section:
                word, _, weight = line.rpartition(":")
                try:
                    kw[word.strip().lower()] = float(weight)
                except ValueError:
                    continue
            elif "lokacij" in section or "location" in section:
                places += [p.strip().lower() for p in line.split(",") if p.strip()]
            elif "isključi" in section or "exclude" in section:
                exclude += [p.strip().lower() for p in line.split(",") if p.strip()]
        return cls(kw, places, exclude)


def _get_json(url: str, body: Optional[dict] = None, timeout: float = 20):
    import urllib.request

    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, headers={
        "User-Agent": UA, "Accept": "application/json",
        **({"Content-Type": "application/json"} if data else {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _money(text) -> float:
    digits = re.sub(r"<[^>]+>", "", str(text or ""))
    m = re.search(r"([\d][\d,\.]*)", digits)
    if not m:
        return 0.0
    try:
        value = float(m.group(1).replace(",", ""))
    except ValueError:
        return 0.0
    if "₹" in digits or "inr" in digits.lower():
        value /= 84
    elif "€" in digits:
        value *= 1.08
    return value


_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug",
                                       "sep", "oct", "nov", "dec"), 1)}


def devpost_deadline(dates: str, now: Optional[datetime] = None) -> Optional[float]:
    now = now or datetime.now(timezone.utc)
    m = re.search(r"-\s*(?:([A-Za-z]{3})\s+)?(\d{1,2}),\s*(\d{4})\s*$", dates or "")
    if not m:
        return None
    month = m.group(1)
    if not month:
        first = re.match(r"\s*([A-Za-z]{3})", dates)
        month = first.group(1) if first else ""
    mon = _MONTHS.get(month[:3].lower())
    if not mon:
        return None
    return datetime(int(m.group(3)), mon, int(m.group(2)), 23, 59, tzinfo=timezone.utc).timestamp()


def from_devpost(pages: int = 2, fetch: Callable = _get_json) -> list[Hackathon]:
    out = []
    for page in range(1, pages + 1):
        data = fetch(DEVPOST.format(page=page))
        items = data.get("hackathons") or []
        for h in items:
            if h.get("invite_only"):
                continue
            loc = (h.get("displayed_location") or {}).get("location") or ""
            themes = [t.get("name", "") for t in h.get("themes") or []]
            out.append(Hackathon(
                id=f"devpost:{h.get('id')}", source="Devpost", title=h.get("title") or "",
                url=h.get("url") or "", organizer=h.get("organization_name") or "",
                themes=themes, location=loc, online=loc.lower() == "online",
                prize_usd=_money(h.get("prize_amount")),
                deadline=devpost_deadline(h.get("submission_period_dates") or ""),
                dates=h.get("submission_period_dates") or "",
                registrations=int(h.get("registrations_count") or 0),
                text=" ".join([h.get("title") or "", h.get("organization_name") or "", *themes])))
        if len(items) < 60:
            break
    return out


def _iso(ts) -> Optional[float]:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(str(ts).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def from_devfolio(fetch: Callable = _get_json) -> list[Hackathon]:
    data = fetch(DEVFOLIO, {"type": "application_open", "from": 0, "size": 40})
    hits = ((data or {}).get("hits") or {}).get("hits") or []
    out = []
    for hit in hits:
        h = hit.get("_source") or {}
        slug = h.get("slug") or ""
        themes = [t.get("name", "") if isinstance(t, dict) else str(t) for t in h.get("themes") or []]
        online = bool(h.get("is_online"))
        loc = "Online" if online else ", ".join(x for x in (h.get("city"), h.get("country")) if x)
        prizes = h.get("prizes") or []
        prize = sum(_money(p.get("amount")) for p in prizes if isinstance(p, dict))
        out.append(Hackathon(
            id=f"devfolio:{slug or h.get('uuid')}", source="Devfolio", title=h.get("name") or "",
            url=f"https://{slug}.devfolio.co/" if slug else "https://devfolio.co/hackathons",
            organizer="", themes=themes, location=loc, online=online, prize_usd=prize,
            deadline=_iso((h.get("settings") or {}).get("reg_ends_at") or h.get("ends_at")),
            dates=str(h.get("starts_at") or "")[:10],
            text=" ".join([h.get("name") or "", h.get("tagline") or "", h.get("desc") or "", *themes])))
    return out


def score(h: Hackathon, profile: Profile, now: Optional[float] = None) -> Hackathon:
    now = now or time.time()
    text = f" {h.text} {h.location} ".lower()
    reasons, fit = [], 0.0
    for word, weight in sorted(profile.keywords.items(), key=lambda kv: -kv[1]):
        if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", text):
            fit += weight
            if len(reasons) < 3:
                reasons.append(word)
    fit_pts = 55 * (1 - math.exp(-fit / 14))
    prize_pts = min(15.0, 3.0 * math.log10(1 + h.prize_usd)) if h.prize_usd else 0.0
    where = h.location.lower()
    place = h.online or any(p in where for p in profile.places)
    place_pts = 15 if place else 0
    days = (h.deadline - now) / 86400 if h.deadline else None
    if days is None:
        time_pts = 6
    elif days < 0:
        time_pts = -100
    elif days < 3:
        time_pts = 2
    elif days <= 45:
        time_pts = 15
    else:
        time_pts = 9
    if any(x in text for x in profile.exclude):
        fit_pts -= 40
    h.score = int(max(0, min(100, round(fit_pts + prize_pts + place_pts + time_pts))))
    if place:
        reasons.append("online" if h.online else h.location.lower())
    if days is not None and days >= 0:
        reasons.append(f"{int(days)} d do roka")
    h.reasons = reasons
    return h


def _load_store(path: Path = STORE) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


_lock = threading.Lock()


def scan(sources: Iterable[Callable[[], list]] = (from_devpost, from_devfolio),
         profile: Optional[Profile] = None, store: Path = STORE) -> list[Hackathon]:
    with _lock:
        profile = profile or Profile.load()
        found, errors = {}, []
        for src in sources:
            try:
                for h in src():
                    if h.title and h.url:
                        found[h.id] = h
            except Exception as e:
                errors.append(f"{getattr(src, '__name__', 'izvor')}: {e}")
        if not found and errors:
            raise RuntimeError("; ".join(errors))
        old = _load_store(store)
        seen = set(old.get("seen") or [])
        ranked = sorted((score(h, profile) for h in found.values()), key=lambda h: -h.score)
        ranked = [h for h in ranked if h.score > 0]
        for h in ranked:
            h.new = h.id not in seen
        doc = {"scanned_at": time.time(), "errors": errors,
               "seen": sorted(seen | set(found)), "items": [asdict(h) for h in ranked[:40]]}
        store.parent.mkdir(parents=True, exist_ok=True)
        store.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        return ranked


def latest(limit: int = 5) -> list[dict]:
    return (_load_store().get("items") or [])[:limit]


def _deadline_text(ts) -> str:
    return time.strftime("%d.%m.", time.localtime(ts)) if ts else "bez roka"


def describe(items: list[dict], limit: int = 3) -> str:
    if not items:
        return "Nema otvorenih hakatona koji odgovaraju AID-u."
    lines = []
    for h in items[:limit]:
        why = ", ".join(h.get("reasons") or [])
        prize = f", nagrade oko {int(h['prize_usd']):,} $".replace(",", ".") if h.get("prize_usd") else ""
        lines.append(f"{h['title']} ({h['source']}, ocena {h['score']}, rok {_deadline_text(h.get('deadline'))}"
                     f"{prize}; {why}) {h['url']}")
    return "Najbolji za AID: " + " | ".join(lines)


def show_card(items: Optional[list] = None) -> None:
    from core.hud_state import STATE

    items = items if items is not None else latest(5)
    rows = [[h["title"][:44] + (" ●" if h.get("new") else ""), str(h["score"]),
             f"{h['source']} · {h.get('location') or ''} · rok {_deadline_text(h.get('deadline'))}",
             h["score"] / 100] for h in items[:5]]
    STATE.update(card={"title": "HAKATONI ZA AID", "tag": time.strftime("%d.%m. %H:%M"),
                       "rows": rows or [["Nema poklapanja", "", "promeni ~/.vortis/aid_profile.md"]]})


def last_summary() -> Optional[list]:
    doc = _load_store()
    if not doc.get("scanned_at"):
        return None
    items = doc.get("items") or []
    new = sum(1 for h in items if h.get("new"))
    return ["Hakaton radar · AID", f"{time.strftime('%H:%M', time.localtime(doc['scanned_at']))}"
            f"{f' · {new} novih' if new else ''}", 1]


def stale(hours: float = 20) -> bool:
    return time.time() - float(_load_store().get("scanned_at") or 0) > hours * 3600

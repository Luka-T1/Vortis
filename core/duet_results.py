from __future__ import annotations

import json
import os
import re
import threading
import time
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from core import duet_bridge
from core.routines import ownership

TIMEOUT = 4.0
MAX_FILES = 80
MAX_BYTES = 400_000
SPOKEN_LIMIT = 650
ITEM_LIMIT = 5
STALE_AFTER = timedelta(hours=48)
FOLDERS = (duet_bridge.INBOX, duet_bridge.DONE)

PREGLED, AGENDA, HAKATONI, KONKURSI, VESTI = "pregled", "agenda", "hakatoni", "konkursi", "vesti"
KINDS = (PREGLED, AGENDA, HAKATONI, KONKURSI, VESTI)
KIND_TITLES = {PREGLED: "jutarnji pregled", AGENDA: "agenda", HAKATONI: "hakatoni",
               KONKURSI: "konkursi", VESTI: "vesti"}
SUPPLIER = "Duet treba da ga pošalje u duet-output"
SUPPLIER_AGENDA = "Agendu sa listom dana unapred treba da pošalje Duet u duet-output."

DAYS = ("ponedeljak", "utorak", "sreda", "četvrtak", "petak", "subota", "nedelja")
MONTHS = {"januar": 1, "februar": 2, "mart": 3, "april": 4, "maj": 5, "jun": 6, "jul": 7,
          "avgust": 8, "septembar": 9, "oktobar": 10, "novembar": 11, "decembar": 12}

_CYRILLIC = dict(zip("абвгдђежзијклљмнњопрстћуфхцчџш",
                     ["a", "b", "v", "g", "d", "dj", "e", "z", "z", "i", "j", "k", "l", "lj", "m", "n",
                      "nj", "o", "p", "r", "s", "t", "c", "u", "f", "h", "c", "c", "dz", "s"]))

KIND_WORDS = (
    (PREGLED, re.compile(r"pregled|jutarnj|morning")),
    (HAKATONI, re.compile(r"hakaton|hackathon")),
    (KONKURSI, re.compile(r"konkurs")),
    (VESTI, re.compile(r"\bvest|vijest|novost|\bnews")),
    (AGENDA, re.compile(r"agend")),
)

INTENTS = (
    ("routines", re.compile(r"\brutin\w*|\bko (ih )?radi\b")),
    ("hackathons", re.compile(r"\bhakaton\w*|\bhackathon\w*")),
    ("exam", re.compile(r"\bkolokvij\w*|\bkolokv\w*|\bispit\w*")),
    ("contests", re.compile(r"\bkonkurs\w*")),
    ("news", re.compile(r"\bvest(i|ima|ij\w*|ju)?\b|\bvijest\w*|\bnovost\w*|\bnews\b")),
    ("agenda", re.compile(r"\bagend\w*|\bplan dana\b|\bsta imam danas\b|\braspored\w*")),
    ("morning", re.compile(r"\bpregled\w*|\bjutarnj\w*")),
)

EXAM_WORDS = {"kolokvijum": re.compile(r"kolokv"), "ispit": re.compile(r"kolokv|ispit")}

FENCE = re.compile(r"```(?:ya?ml|json)?\s*\n(.*?)```", re.S)
ITEM_KEYS = ("items", "hakatoni", "hackathons", "konkursi", "vesti", "news")
DATE_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})")
DATE_DOTTED = re.compile(r"(?<![\d:])(\d{1,2})\.\s?(\d{1,2})\.(?:\s?(\d{4}))?")
DATE_WORDS = re.compile(r"(?<![\d:])(\d{1,2})\.?\s+(januar|februar|mart|april|maj|jun|jul|avgust|"
                        r"septembar|oktobar|novembar|decembar)\w*(?:\s+(\d{4}))?")
STAMP = re.compile(r"^(\d{8})-(\d{4})")
STAMP_DASHED = re.compile(r"^(\d{4})-(\d{2})-(\d{2})-(\d{2})(\d{2})")


def fold(text) -> str:
    text = str(text or "").lower().replace("đ", "dj")
    text = "".join(_CYRILLIC.get(ch, ch) for ch in text)
    text = unicodedata.normalize("NFKD", text)
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(text.split())


def intent(text) -> str | None:
    folded = fold(text)
    for name, pattern in INTENTS:
        if pattern.search(folded):
            return name
    return None


@dataclass
class Doc:
    kind: str
    name: str
    path: str
    when: datetime
    meta: dict
    body: str
    origin: str


@dataclass
class Sources:
    duet_dir: Path | None = None
    local_dirs: tuple = ()
    agenda_path: Path | None = None
    timeout: float = TIMEOUT


@dataclass
class Answer:
    intent: str
    text: str
    found: bool
    source: str = ""
    as_of: datetime | None = None
    age_seconds: float | None = None
    data: dict = field(default_factory=dict)
    problems: list = field(default_factory=list)


def default_sources() -> Sources:
    from core import agenda

    return Sources(duet_dir=duet_bridge.duet_dir(),
                   local_dirs=(duet_bridge.HOME / "duet-local", duet_bridge.HOME / "results"),
                   agenda_path=agenda.PATH)


def _now(now: datetime | None) -> datetime:
    return (now or datetime.now()).astimezone()


def age_text(when: datetime, now: datetime) -> str:
    seconds = max(0, int((now - when).total_seconds()))
    if seconds < 90:
        return "pre manje od minut"
    if seconds < 3600:
        return f"pre {seconds // 60} min"
    if seconds < 86400:
        hours, minutes = divmod(seconds // 60, 60)
        return f"pre {hours} h" + (f" {minutes} min" if minutes else "")
    days = seconds // 86400
    return "pre 1 dan" if days == 1 else f"pre {days} dana"


def stamp_text(when: datetime) -> str:
    return when.astimezone().strftime("%d.%m.%Y. u %H:%M")


def kind_of(meta: dict, name: str, body: str) -> str | None:
    for field_name in ("routine", "kind", "rutina"):
        value = fold(meta.get(field_name))
        if value:
            for kind, pattern in KIND_WORDS:
                if pattern.search(value):
                    return kind
    if fold(meta.get("type")) == "agenda":
        return AGENDA
    if fold(meta.get("type")) == "pregled":
        return PREGLED
    stem = fold(Path(name).stem)
    stem = re.sub(r"^\d{8}-\d{4}[_-]?|^\d{4}-\d{2}-\d{2}-\d{4}-?", "", stem)
    for kind, pattern in KIND_WORDS:
        if pattern.search(stem):
            return kind
    if not meta:
        for line in body.splitlines():
            if line.strip():
                head = fold(line.lstrip("# "))[:40]
                for kind, pattern in KIND_WORDS:
                    if pattern.search(head):
                        return kind
                break
    return None


def _when_of(meta: dict, name: str, mtime: float) -> datetime:
    stamp = duet_bridge.aware(meta.get("created"))
    if stamp is not None:
        return stamp.astimezone()
    match = STAMP.match(name)
    if match:
        try:
            return datetime.strptime(match.group(1) + match.group(2), "%Y%m%d%H%M").astimezone()
        except ValueError:
            pass
    match = STAMP_DASHED.match(name)
    if match:
        try:
            return datetime(*(int(g) for g in match.groups())).astimezone()
        except ValueError:
            pass
    return datetime.fromtimestamp(mtime).astimezone()


def _read_doc(path: Path, origin: str, stop: threading.Event) -> Doc | None:
    if stop.is_set():
        return None
    try:
        info = path.stat()
        if info.st_size > MAX_BYTES:
            return None
        text = duet_bridge.read_text(path)
    except (OSError, ValueError):
        return None
    try:
        meta, body = duet_bridge.parse_document(text)
    except ValueError:
        if text.lstrip("\ufeff").startswith("---"):
            return None
        meta, body = {}, text.strip()
    kind = kind_of(meta, path.name, body)
    if kind is None:
        return None
    return Doc(kind, path.name, str(path), _when_of(meta, path.name, info.st_mtime), meta, body, origin)


def _scan_folder(folder: Path, origin: str, stop: threading.Event, only_duet: bool = False) -> list[Doc]:
    names = []
    with os.scandir(folder) as entries:
        for entry in entries:
            if stop.is_set():
                return []
            lower = entry.name.lower()
            if lower.endswith(".md") and not entry.name.startswith("."):
                if only_duet and "duet" not in lower:
                    continue
                names.append(entry.name)
    names.sort(reverse=True)
    docs = []
    for name in names[:MAX_FILES]:
        doc = _read_doc(folder / name, origin, stop)
        if doc is not None:
            docs.append(doc)
    return docs


def _agenda_days(path: Path | None) -> tuple[dict, datetime | None]:
    if path is None:
        return {}, None
    try:
        info = path.stat()
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}, None
    days = data.get("days") if isinstance(data, dict) else None
    if not isinstance(days, dict):
        return {}, None
    return days, datetime.fromtimestamp(info.st_mtime).astimezone()


@dataclass
class Loaded:
    docs: list = field(default_factory=list)
    agenda_days: dict = field(default_factory=dict)
    agenda_when: datetime | None = None
    problems: list = field(default_factory=list)


def load(sources: Sources | None = None) -> Loaded:
    src = sources or default_sources()
    stop = threading.Event()
    jobs: list[tuple[str, threading.Thread, dict]] = []

    def start(label: str, fn) -> None:
        box: dict = {}

        def work() -> None:
            try:
                box["value"] = fn()
            except Exception as exc:
                box["error"] = f"{type(exc).__name__}: {exc}"

        thread = threading.Thread(target=work, daemon=True, name=f"duet-results-{label}")
        thread.start()
        jobs.append((label, thread, box))

    if src.duet_dir is not None:
        for folder in FOLDERS:
            start(f"duet:{folder}", lambda folder=folder: _scan_folder(src.duet_dir / folder, folder, stop))
    for index, directory in enumerate(src.local_dirs):
        start(f"local:{index}", lambda directory=directory: _scan_folder(
            Path(directory), "lokalna kopija", stop, only_duet=Path(directory).name == "results"))
    start("agenda", lambda: _agenda_days(src.agenda_path))

    deadline = time.monotonic() + max(0.05, src.timeout)
    out = Loaded()
    for label, thread, box in jobs:
        thread.join(max(0.0, deadline - time.monotonic()))
        if thread.is_alive():
            stop.set()
            out.problems.append(f"{label}: nije odgovorio na vreme")
            continue
        if "error" in box:
            out.problems.append(f"{label}: {box['error']}")
            continue
        value = box.get("value")
        if label == "agenda" and value:
            out.agenda_days, out.agenda_when = value
        elif label != "agenda" and value:
            out.docs.extend(value)
    if src.duet_dir is None:
        out.problems.append("DUET_DIR nije podešen")
    out.docs.sort(key=lambda d: d.when, reverse=True)
    return out


def newest(loaded: Loaded, kind: str) -> Doc | None:
    for doc in loaded.docs:
        if doc.kind == kind:
            return doc
    return None


def _unavailable(loaded: Loaded) -> str:
    drive = [p for p in loaded.problems if p.startswith("duet:") or p.startswith("DUET_DIR")]
    return " Folder sa Duet rezultatima trenutno nije dostupan, pa nisam mogao da proverim." if drive else ""


def no_data(intent_name: str, kind: str, loaded: Loaded, what: str) -> Answer:
    text = (f"Nemam podatke o {what}: u duet-output ni u done nema fajla tipa {kind}."
            f"{_unavailable(loaded)} {SUPPLIER}.")
    return Answer(intent_name, text.replace("  ", " "), False, problems=list(loaded.problems))


def _clean_line(line: str) -> str:
    line = re.sub(r"[*_`>#]+", "", line)
    line = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", line)
    line = re.sub(r"^\s*(?:[-+•]|\d+[.)])\s*", "", line)
    line = line.replace("|", " ")
    return " ".join(line.split())


def summarize(body: str, limit: int = SPOKEN_LIMIT) -> str:
    plain = FENCE.sub("", body or "")
    lines = []
    for raw in plain.splitlines():
        line = _clean_line(raw)
        if not line or set(line) <= set("-=: "):
            continue
        if re.fullmatch(r"(?i)tl;?dr:?", line):
            continue
        lines.append(line)
    out, size = [], 0
    for line in lines:
        if size + len(line) > limit and out:
            break
        out.append(line[:limit])
        size += len(line) + 2
    text = "; ".join(out) if len(out) > 1 else (out[0] if out else "")
    return text[:limit].rstrip(" ;")


def _header(doc: Doc, label: str, now: datetime) -> str:
    stale = " Pažnja: podatak je star." if now - doc.when > STALE_AFTER else ""
    return f"{label} (fajl {doc.name}, {stamp_text(doc.when)}, {age_text(doc.when, now)}).{stale}"


def _answer_from(doc: Doc, intent_name: str, text: str, now: datetime, data: dict | None = None) -> Answer:
    return Answer(intent_name, text, True, doc.name, doc.when, max(0.0, (now - doc.when).total_seconds()),
                  data or {})


def parse_date(value, ref: date) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = fold(value)
    if not text:
        return None
    found = DATE_ISO.search(text)
    if found:
        try:
            return date(int(found.group(1)), int(found.group(2)), int(found.group(3)))
        except ValueError:
            return None
    for pattern, month_of in ((DATE_DOTTED, lambda m: int(m.group(2))),
                              (DATE_WORDS, lambda m: MONTHS[m.group(2)])):
        found = pattern.search(text)
        if not found:
            continue
        try:
            day, month = int(found.group(1)), month_of(found)
            if found.group(3):
                return date(int(found.group(3)), month, day)
            guess = date(ref.year, month, day)
        except (ValueError, KeyError):
            continue
        return guess if guess >= ref - timedelta(days=180) else date(ref.year + 1, month, day)
    return None


def _last_date(text: str, ref: date) -> date | None:
    folded = fold(text)
    hits = []
    for pattern in (DATE_ISO, DATE_DOTTED, DATE_WORDS):
        for found in pattern.finditer(folded):
            parsed = parse_date(found.group(0), ref)
            if parsed:
                hits.append((found.start(), parsed))
    return max(hits)[1] if hits else None


def _item_from_mapping(row: dict, ref: date) -> dict | None:
    def pick(*keys):
        for key in keys:
            value = row.get(key)
            if value not in (None, ""):
                return value
        return None

    name = pick("name", "title", "naziv", "ime")
    if not name:
        return None
    raw = pick("deadline", "rok", "do", "end", "date", "datum")
    return {"name": " ".join(str(name).split()), "deadline": parse_date(raw, ref) if raw else None,
            "raw_deadline": str(raw) if raw else "", "url": str(pick("url", "link") or ""),
            "note": " ".join(str(pick("note", "napomena", "place", "location", "source") or "").split())}


def extract_items(doc: Doc, ref: date) -> list[dict]:
    blocks = []
    for key in ITEM_KEYS:
        if isinstance(doc.meta.get(key), list):
            blocks.append(doc.meta[key])
    if not blocks:
        for block in FENCE.findall(doc.body or ""):
            try:
                data = yaml.safe_load(block)
            except yaml.YAMLError:
                continue
            if isinstance(data, dict):
                blocks.extend(data[k] for k in ITEM_KEYS if isinstance(data.get(k), list))
            elif isinstance(data, list):
                blocks.append(data)
    items = []
    for block in blocks:
        for row in block:
            item = _item_from_mapping(row, ref) if isinstance(row, dict) else None
            if item is None and isinstance(row, str) and row.strip():
                item = {"name": _clean_line(row), "deadline": _last_date(row, ref), "raw_deadline": "",
                        "url": "", "note": ""}
            if item:
                items.append(item)
    if items:
        return items
    for raw in FENCE.sub("", doc.body or "").splitlines():
        if re.match(r"^\s*(?:[-*+•]|\d+[.)]|\|)\s*\S", raw) and not re.fullmatch(r"[\s|:-]+", raw):
            line = _clean_line(raw)
            if line:
                items.append({"name": line, "deadline": _last_date(raw, ref), "raw_deadline": "",
                              "url": "", "note": ""})
    return items


def upcoming(items: list[dict], today: date) -> tuple[list[dict], int]:
    live = [i for i in items if i["deadline"] is None or i["deadline"] >= today]
    live.sort(key=lambda i: (i["deadline"] is None, i["deadline"] or today, i["name"]))
    return live, len(items) - len(live)


def _item_line(item: dict) -> str:
    when = f", rok {item['deadline'].strftime('%d.%m.%Y.')}" if item["deadline"] else ""
    return f"{item['name']}{when}"


def _list_answer(intent_name: str, kind: str, noun: str, about: str, loaded: Loaded, now: datetime) -> Answer:
    doc = newest(loaded, kind)
    if doc is None:
        return no_data(intent_name, kind, loaded, about)
    today = now.date()
    items = extract_items(doc, doc.when.date())
    live, past = upcoming(items, today)
    head = _header(doc, noun.capitalize(), now)
    if not live:
        extra = f" Njih {past} je već isteklo." if past else ""
        text = f"{head} Nema aktuelnih stavki.{extra}"
    else:
        shown = live[:ITEM_LIMIT]
        more = f" i još {len(live) - len(shown)}" if len(live) > len(shown) else ""
        lines = "; ".join(f"{n}) {_item_line(i)}" for n, i in enumerate(shown, 1))
        skipped = f" Istekle stavke ({past}) preskačem." if past else ""
        text = f"{head} Aktuelno: {lines}{more}.{skipped}"
    data = {"items": [{**i, "deadline": i["deadline"].isoformat() if i["deadline"] else ""} for i in live],
            "skipped_past": past}
    return _answer_from(doc, intent_name, text, now, data)


def hackathons(loaded: Loaded, now: datetime) -> Answer:
    return _list_answer("hackathons", HAKATONI, "hakatoni", "hakatonima", loaded, now)


def contests(loaded: Loaded, now: datetime) -> Answer:
    return _list_answer("contests", KONKURSI, "konkursi", "konkursima", loaded, now)


def news(loaded: Loaded, now: datetime) -> Answer:
    doc = newest(loaded, VESTI)
    if doc is None:
        return no_data("news", VESTI, loaded, "vestima")
    items = extract_items(doc, doc.when.date())
    if items and any(i["name"] for i in items):
        shown = items[:ITEM_LIMIT]
        more = f" i još {len(items) - len(shown)}" if len(items) > len(shown) else ""
        body = "; ".join(f"{n}) {i['name']}" for n, i in enumerate(shown, 1)) + more
    else:
        body = summarize(doc.body)
    text = f"{_header(doc, 'Vesti', now)} {body}." if body else f"{_header(doc, 'Vesti', now)} Fajl nema sadržaja."
    return _answer_from(doc, "news", text, now, {"items": [i["name"] for i in items]})


def _script(doc) -> str:
    if fold(doc.meta.get("type")) != "pregled":
        return ""
    from core import report_reader

    text = " ".join(c.text for c in report_reader.build_chunks(doc.body) if not c.extra)
    return text[:SPOKEN_LIMIT]


def morning(loaded: Loaded, now: datetime) -> Answer:
    doc = newest(loaded, PREGLED)
    if doc is None:
        return no_data("morning", PREGLED, loaded, "jutarnjem pregledu")
    spoken = " ".join(str(doc.meta.get("speak") or "").split()) or _script(doc) or summarize(doc.body)
    head = _header(doc, "Jutarnji pregled", now)
    text = f"{head} {spoken}" if spoken else f"{head} Fajl nema sadržaja."
    return _answer_from(doc, "morning", text, now, {"summary": spoken})


def _agenda_entries(loaded: Loaded) -> dict[str, tuple[dict, datetime, str]]:
    from core import agenda

    best: dict[str, tuple[dict, datetime, str]] = {}

    def offer(day: str, entry: dict, when: datetime, source: str) -> None:
        if day not in best or when > best[day][1]:
            best[day] = (entry, when, source)

    for day, entry in loaded.agenda_days.items():
        if isinstance(entry, dict) and loaded.agenda_when:
            offer(day, entry, loaded.agenda_when, "agenda.json")
    for doc in loaded.docs:
        if doc.kind != AGENDA:
            continue
        try:
            meta = duet_bridge.agenda_meta(doc.meta, doc.body)
            rows = meta.get("days") if isinstance(meta.get("days"), list) and meta.get("days") else [meta]
            for row in rows[:14]:
                if isinstance(row, dict):
                    if not row.get("date") and meta.get("date"):
                        row = {**row, "date": meta["date"]}
                    entry = agenda.parse(row)
                    offer(entry["date"], entry, doc.when, doc.name)
        except (ValueError, TypeError):
            continue
    return best


def _count(n: int, one: str, few: str, many: str) -> str:
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} {one}"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} {few}"
    return f"{n} {many}"


def _day_label(day: date, today: date) -> str:
    delta = (day - today).days
    base = {0: "danas", 1: "sutra", 2: "prekosutra"}.get(delta, DAYS[day.weekday()])
    return f"{base} {day.strftime('%d.%m.')}"


def _event_clock(event: dict) -> str:
    try:
        return datetime.fromisoformat(event["start"]).strftime("%H:%M")
    except (KeyError, ValueError):
        return ""


def agenda_answer(loaded: Loaded, now: datetime) -> Answer:
    entries = _agenda_entries(loaded)
    today = now.date()
    horizon = [(today + timedelta(days=i)) for i in range(0, 3)]
    present = [(d, entries[d.isoformat()]) for d in horizon if d.isoformat() in entries]
    if not present:
        base = no_data("agenda", AGENDA, loaded, "agendi")
        if entries:
            last = max(entries)
            base.text = (f"U agendi nema unosa za danas ni naredna dva dana; poslednji dan koji imam je "
                         f"{last}. {SUPPLIER_AGENDA}")
        return base
    parts, sources, newest_when = [], [], None
    for day, (entry, when, source) in present:
        events = entry.get("events", [])
        todo = entry.get("todoist_due", [])
        pieces = [_count(len(events), "događaj", "događaja", "događaja") if events else "bez događaja"]
        if events:
            pieces.append(", ".join(f"{_event_clock(e)} {e['title']}".strip() for e in events[:ITEM_LIMIT]))
        if todo:
            late = sum(1 for t in todo if t.get("overdue"))
            pieces.append(f"Todoist {len(todo)}" + (f", kasni {late}" if late else ""))
        parts.append(f"{_day_label(day, today)}: " + "; ".join(pieces))
        if source not in sources:
            sources.append(source)
        newest_when = when if newest_when is None or when > newest_when else newest_when
    text = (f"Agenda (izvor {', '.join(sources)}, ažurirano {stamp_text(newest_when)}, "
            f"{age_text(newest_when, now)}). " + ". ".join(parts) + ".")
    if now - newest_when > STALE_AFTER:
        text += " Pažnja: podatak je star."
    data = {"days": {d.isoformat(): e for d, (e, _, _) in present}}
    return Answer("agenda", text, True, ", ".join(sources), newest_when,
                  max(0.0, (now - newest_when).total_seconds()), data)


def _exam_candidates(loaded: Loaded, pattern: re.Pattern, now: datetime) -> list[dict]:
    found = {}
    for day, (entry, when, source) in _agenda_entries(loaded).items():
        for event in entry.get("events", []):
            if not pattern.search(fold(event.get("title"))):
                continue
            try:
                start = datetime.fromisoformat(event["start"])
            except (KeyError, ValueError):
                continue
            if start.tzinfo is None:
                start = start.astimezone()
            if start < now:
                continue
            key = (start.astimezone().isoformat(), fold(event["title"]))
            if key not in found or when > found[key]["when"]:
                found[key] = {"title": event["title"], "start": start, "when": when, "source": source}
    return sorted(found.values(), key=lambda c: c["start"])


def _exam_from_text(loaded: Loaded, pattern: re.Pattern, now: datetime) -> list[dict]:
    out = []
    for doc in loaded.docs:
        if doc.kind not in (PREGLED, AGENDA):
            continue
        for raw in FENCE.sub("", doc.body or "").splitlines():
            if not pattern.search(fold(raw)):
                continue
            day = _last_date(raw, doc.when.date())
            if day and day >= now.date():
                start = datetime(day.year, day.month, day.day).astimezone()
                out.append({"title": _clean_line(raw), "start": start, "when": doc.when,
                            "source": doc.name, "day_only": True})
    return sorted(out, key=lambda c: c["start"])


def next_exam(loaded: Loaded, now: datetime, word: str = "kolokvijum") -> Answer:
    pattern = EXAM_WORDS.get(word, EXAM_WORDS["kolokvijum"])
    options = _exam_candidates(loaded, pattern, now) or _exam_from_text(loaded, pattern, now)
    if not options:
        entries = _agenda_entries(loaded)
        covers = f" Agenda koju imam sa Duetom ide do {max(entries)}." if entries else ""
        what = "kolokvijuma" if word == "kolokvijum" else "ispita"
        text = (f"Ne vidim nijedan predstojeći {word} u agendi ni u pregledu.{covers} " + SUPPLIER_AGENDA)
        if not entries and not loaded.docs:
            text = f"Nemam podatke o {what}: nema agende ni pregleda od Dueta.{_unavailable(loaded)} {SUPPLIER}."
        return Answer("exam", text.replace("  ", " "), False, problems=list(loaded.problems))
    first = options[0]
    start = first["start"].astimezone()
    delta = (start.date() - now.date()).days
    when_text = {0: "danas", 1: "sutra"}.get(delta, f"za {delta} dana")
    clock = "" if first.get("day_only") else f" u {start.strftime('%H:%M')}"
    text = (f"Sledeći {word}: „{first['title']}“, {DAYS[start.weekday()]} {start.strftime('%d.%m.%Y.')}{clock} "
            f"({when_text}). Izvor {first['source']}, ažurirano {stamp_text(first['when'])}, "
            f"{age_text(first['when'], now)}.")
    if now - first["when"] > STALE_AFTER:
        text += " Pažnja: podatak je star."
    return Answer("exam", text, True, first["source"], first["when"],
                  max(0.0, (now - first["when"]).total_seconds()),
                  {"title": first["title"], "start": start.isoformat(),
                   "others": [{"title": o["title"], "start": o["start"].isoformat()} for o in options[1:4]]})


def _own_routines() -> list[str]:
    try:
        from core.routines import desktop

        engine = desktop.engine()
        if engine is None:
            return []
        return [r["name"] for r in engine.list() if not r.get("system") and r.get("enabled")]
    except Exception:
        return []


def _routine_line(row: dict) -> str:
    return f"{row['name']} ({row['schedule']})"


def routines_answer(loaded: Loaded | None, now: datetime) -> Answer:
    rows = ownership.entries()
    moved = [r for r in rows if r["category"] == ownership.MOVED]
    duet = [r for r in moved if r["owner"] == ownership.DUET]
    here = [r for r in moved if r["owner"] == ownership.VORTIS]
    local = [r for r in rows if r["category"] == ownership.LOCAL]
    technical = [r for r in rows if r["category"] == ownership.TECHNICAL]
    parts = ["Duet vodi: " + "; ".join(_routine_line(r) for r in duet)
             + ". Rezultate šalje u duet-output, a obaveštenja ti stižu na telefon."]
    if here:
        parts.append("Vraćene su Vortisu: " + "; ".join(_routine_line(r) for r in here) + ".")
    parts.append("Vortis vodi: " + "; ".join(_routine_line(r) for r in local) + ".")
    parts.append("Tehnički poslovi, nisu obaveštenja: " + ", ".join(r["name"] for r in technical) + ".")
    own = _own_routines()
    if own:
        parts.append("Podsetnike i rutine koje si sam zadao izvršavam: " + "; ".join(own[:5]) + ".")
    data = {"entries": rows}
    if loaded is not None:
        latest = {}
        for kind in KINDS:
            doc = newest(loaded, kind)
            if doc:
                latest[kind] = {"file": doc.name, "when": doc.when.isoformat()}
        data["latest_results"] = latest
        if latest:
            parts.append("Poslednji rezultati Dueta: " + "; ".join(
                f"{KIND_TITLES[k]} {age_text(datetime.fromisoformat(v['when']), now)}"
                for k, v in latest.items()) + ".")
    return Answer("routines", " ".join(parts), True, "core/routines/ownership.py", None, None, data)


def respond(text, now: datetime | None = None, sources: Sources | None = None) -> Answer | None:
    name = intent(text)
    if name is None:
        return None
    moment = _now(now)
    if name == "routines":
        loaded = load(sources)
        return routines_answer(loaded, moment)
    loaded = load(sources)
    if name == "hackathons":
        return hackathons(loaded, moment)
    if name == "contests":
        return contests(loaded, moment)
    if name == "exam":
        word = "ispit" if re.search(r"\bispit", fold(text)) and "kolokv" not in fold(text) else "kolokvijum"
        return next_exam(loaded, moment, word)
    if name == "news":
        return news(loaded, moment)
    if name == "agenda":
        return agenda_answer(loaded, moment)
    return morning(loaded, moment)


def on_screen(text, now: datetime | None = None, sources: Sources | None = None) -> str | None:
    if intent(text) != "morning" or re.search(r"\b(sta|bilo|pise|procita\w*|cita\w*|read)\b", fold(text)):
        return None
    doc = newest(load(sources), PREGLED)
    if doc is None:
        return None
    try:
        from core import reports
        from gui import web_hud

        title = str(doc.meta.get("title") or "Jutarnji pregled")
        web_hud.show_doc(title, tag="DUET", html=reports.render(title, doc.body),
                         text=doc.body[:4000], keep=True)
    except Exception as e:
        print(f"[Duet] overview not shown: {e}")
        return None
    return f"Jutarnji pregled je na ekranu, ser, {age_text(doc.when, _now(now))}."


def answer(text, now: datetime | None = None, sources: Sources | None = None) -> str | None:
    result = respond(text, now, sources)
    return result.text if result is not None else None

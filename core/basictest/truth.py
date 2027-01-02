from __future__ import annotations

import json
import os
import re
import shutil
import socket
import subprocess
import threading
import time
import unicodedata
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOME = Path.home() / ".vortis"
FLAGS = getattr(subprocess, "CREATE_NO_WINDOW", 0)

CYRILLIC = dict(zip("абвгдђежзијклљмнњопрстћуфхцчџш",
                    ["a", "b", "v", "g", "d", "dj", "e", "z", "z", "i", "j", "k", "l", "lj", "m", "n",
                     "nj", "o", "p", "r", "s", "t", "c", "u", "f", "h", "c", "c", "dz", "s"]))
SMALL = {"nula": 0, "jedan": 1, "jedna": 1, "jedno": 1, "jednu": 1, "jednog": 1, "dva": 2, "dve": 2, "dvije": 2,
         "tri": 3, "cetiri": 4, "pet": 5, "sest": 6, "sedam": 7, "osam": 8, "devet": 9, "deset": 10, "jedanaest": 11,
         "dvanaest": 12, "trinaest": 13, "cetrnaest": 14, "petnaest": 15, "sesnaest": 16, "sedamnaest": 17,
         "osamnaest": 18, "devetnaest": 19, "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
         "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
         "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18, "nineteen": 19}
TENS = {"dvadeset": 20, "trideset": 30, "cetrdeset": 40, "pedeset": 50, "sezdeset": 60, "sedamdeset": 70,
        "osamdeset": 80, "devedeset": 90, "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
        "seventy": 70, "eighty": 80, "ninety": 90}
HUNDREDS = {"sto": 100, "stotinu": 100, "dvesta": 200, "dvjesta": 200, "dvesto": 200, "trista": 300, "tristo": 300,
            "cetiristo": 400, "petsto": 500, "seststo": 600, "sesto": 600, "sedamsto": 700, "osamsto": 800,
            "devetsto": 900}
ORDINAL = {"prvi": 1, "drugi": 2, "treci": 3, "cetvrti": 4, "peti": 5, "sesti": 6, "sedmi": 7, "osmi": 8, "deveti": 9,
           "deseti": 10, "jedanaesti": 11, "dvanaesti": 12, "trinaesti": 13, "cetrnaesti": 14, "petnaesti": 15,
           "sesnaesti": 16, "sedamnaesti": 17, "osamnaesti": 18, "devetnaesti": 19, "dvadeseti": 20, "trideseti": 30}
THOUSAND = ("hiljadu", "hiljada", "hiljade", "thousand")
POINT = ("zarez", "koma", "point")


def fold(text) -> str:
    s = "".join(CYRILLIC.get(ch, ch) for ch in str(text or "").lower().replace("đ", "dj"))
    s = "".join(ch for ch in unicodedata.normalize("NFKD", s) if not unicodedata.combining(ch))
    return " ".join(s.split())


def _word(token: str):
    bare = re.sub(r"(oga|og|om|oj|e|a|u)$", "i", token)
    if token in SMALL:
        return "small", SMALL[token]
    if token in TENS:
        return "tens", TENS[token]
    if token in HUNDREDS:
        return "hundreds", HUNDREDS[token]
    if token.endswith("naeststo") and token[:-3] in SMALL:
        return "hundreds", SMALL[token[:-3]] * 100
    if token in ("hundred", "stotina", "stotine"):
        return "times100", 100
    if token in THOUSAND:
        return "thousand", 1000
    if token in ORDINAL or bare in ORDINAL:
        return "small" if ORDINAL.get(token, ORDINAL.get(bare)) < 20 else "tens", ORDINAL.get(token, ORDINAL.get(bare))
    return None


def digits(text) -> str:
    tokens = re.findall(r"\d+(?:[.,:]\d+)*|[^\W\d_]+|[^\w\s]|_", fold(text))
    out, i = [], 0
    while i < len(tokens):
        if _word(tokens[i]) is None:
            out.append(tokens[i])
            i += 1
            continue
        total, part, rank = 0, 0, 4
        while i < len(tokens):
            step = i
            if tokens[step] in ("i", "and", "-") and step + 1 < len(tokens) and rank in (2, 3) and _word(tokens[step + 1]):
                step += 1
            found = _word(tokens[step])
            if not found:
                break
            kind, value = found
            if kind == "thousand":
                total, part, rank = total + (part or 1) * 1000, 0, 4
            elif kind == "times100":
                part, rank = (part or 1) * 100, 3
            elif kind == "hundreds" and rank > 3:
                part, rank = part + value, 3
            elif kind == "tens" and rank > 2:
                part, rank = part + value, 2
            elif kind == "small" and rank > 1 and not (rank == 2 and value > 9):
                part, rank = part + value, 1
            else:
                break
            i = step + 1
        whole = str(total + part)
        if i + 1 < len(tokens) and tokens[i] in POINT:
            tail = _word(tokens[i + 1])
            if tail:
                whole, i = f"{whole}.{tail[1]}", i + 2
            elif tokens[i + 1].isdigit():
                whole, i = f"{whole}.{tokens[i + 1]}", i + 2
        out.append(whole)
    return " ".join(out)


def numbers(text) -> list[float]:
    found = []
    for raw in re.findall(r"(?<![\w.])\d+(?:[.,]\d+)?", digits(text)):
        found.append(float(raw.replace(",", ".")))
    return found


def clocks(text) -> list[int]:
    s = digits(text)
    out = []
    for h, m in re.findall(r"(?<!\d)(\d{1,2})\s*[:.]\s*(\d{2})(?!\d)", s):
        if int(h) < 24 and int(m) < 60:
            out.append(int(h) * 60 + int(m))
    s = re.sub(r"\boh\b", " ", s)
    gap = r"(?:\s*(?:sati|sata|sat|casova|casa|h|o clock)\s*(?:,|i|and)?\s*|\s*(?:i|and)\s*|\s+)"
    for h, m in re.findall(r"(?<!\d)(\d{1,2})" + gap + r"(\d{1,2})(?!\d)", s):
        if int(h) < 24 and int(m) < 60:
            out.append(int(h) * 60 + int(m))
    for h in re.findall(r"\bpola\s+(\d{1,2})", s):
        out.append((int(h) * 60 - 30) % 1440)
    for m, h in re.findall(r"(\d{1,2})\s*(?:minut\w*)?\s*do\s*(\d{1,2})", s):
        out.append((int(h) * 60 - int(m)) % 1440)
    for m, h in re.findall(r"(\d{1,2})\s*(?:minutes?)?\s*past\s*(\d{1,2})", s):
        out.append(int(h) * 60 + int(m))
    for h in re.findall(r"tacno\s*(\d{1,2})\b|(?<!\d)(\d{1,2})\s*(?:sati|casova)\s*(?:tacno)", s):
        value = next((x for x in h if x), "")
        if value:
            out.append(int(value) * 60)
    return out


class Meter:
    def __init__(self, step: float = 0.5, keep: float = 45.0):
        self.step, self.keep = step, keep
        self.rows: list[tuple[float, float, float, float]] = []
        self._stop = threading.Event()
        self._lock = threading.Lock()

    def start(self) -> "Meter":
        threading.Thread(target=self._loop, name="basic-test-meter", daemon=True).start()
        return self

    def _loop(self) -> None:
        import psutil

        last = psutil.cpu_times()
        while not self._stop.wait(self.step):
            now = psutil.cpu_times()
            total = sum(now[:3]) - sum(last[:3])
            idle = now.idle - last.idle
            last = now
            ram = psutil.virtual_memory()
            share = 100.0 * (1 - idle / total) if total > 0 else 0.0
            with self._lock:
                self.rows.append((time.monotonic(), share, ram.percent, ram.used / 1024 ** 3))
                edge = time.monotonic() - self.keep
                self.rows = [r for r in self.rows if r[0] >= edge]

    def span(self, column: int, seconds: float = 40.0) -> tuple[float, float] | None:
        edge = time.monotonic() - seconds
        with self._lock:
            values = [r[column] for r in self.rows if r[0] >= edge]
        return (min(values), max(values)) if values else None

    def stop(self) -> None:
        self._stop.set()


def _powershell(script: str, timeout: float = 25.0) -> str:
    done = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=FLAGS)
    return done.stdout or ""


def _rows(script: str) -> list[dict]:
    try:
        data = json.loads(_powershell(script + " | ConvertTo-Json -Compress") or "[]")
    except (ValueError, subprocess.SubprocessError, OSError):
        return []
    return data if isinstance(data, list) else [data]


def processes() -> list[dict]:
    out = []
    for row in _rows("Get-CimInstance Win32_PerfFormattedData_PerfProc_Process | "
                     "Select-Object Name,IDProcess,PercentProcessorTime,WorkingSet,WorkingSetPrivate"):
        name = re.sub(r"#\d+$", "", str(row.get("Name") or ""))
        if name.lower() in ("_total", "idle"):
            continue
        out.append({"name": name, "cpu": float(row.get("PercentProcessorTime") or 0),
                    "ws": float(row.get("WorkingSet") or 0), "private": float(row.get("WorkingSetPrivate") or 0)})
    return out


def top_names(rows: list[dict], column: str, count: int) -> list[str]:
    total: dict[str, float] = {}
    for row in rows:
        total[row["name"].lower()] = total.get(row["name"].lower(), 0.0) + row[column]
    grouped = sorted((n for n in total if total[n] > 0), key=lambda n: -total[n])[:count]
    single = [r["name"].lower() for r in sorted(rows, key=lambda r: -r[column])[:max(1, count // 2)] if r[column] > 0]
    return list(dict.fromkeys(grouped + single))


def temperature() -> float | None:
    rows = _rows("Get-CimInstance Win32_PerfFormattedData_Counters_ThermalZoneInformation | Select-Object Name,Temperature")
    cpu = [float(r.get("Temperature") or 0) - 273.15 for r in rows if "cpu" in str(r.get("Name") or "").lower()]
    cpu = [t for t in cpu if 5 < t < 120]
    return max(cpu) if cpu else None


def network(timeout: float = 2.5) -> bool:
    for host in (("1.1.1.1", 443), ("8.8.8.8", 53), ("9.9.9.9", 443)):
        try:
            with socket.create_connection(host, timeout=timeout):
                return True
        except OSError:
            continue
    return False


def uptime_minutes() -> float:
    import ctypes

    if os.name == "nt":
        tick = ctypes.windll.kernel32.GetTickCount64
        tick.restype = ctypes.c_ulonglong
        return tick() / 60000.0
    import psutil

    return (time.time() - psutil.boot_time()) / 60.0


def process_count() -> int:
    import psutil

    return len(psutil.pids())


def git(*args: str) -> str:
    try:
        done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True, encoding="utf-8",
                              timeout=10, creationflags=FLAGS)
        return (done.stdout or "").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def send_enabled() -> bool:
    value = os.environ.get("VORTIS_SEND_ENABLED", "")
    if not value:
        for path in (ROOT / ".env", HOME / "cloud-keys.env"):
            try:
                hit = re.search(r"^\s*VORTIS_SEND_ENABLED\s*=\s*[\"']?([^\"'\s]*)", path.read_text(encoding="utf-8"), re.M)
            except OSError:
                continue
            if hit:
                value = hit.group(1)
                break
    return value.strip() == "1"


def agenda_days() -> dict:
    try:
        return json.loads((HOME / "agenda.json").read_text(encoding="utf-8")).get("days") or {}
    except (OSError, ValueError):
        return {}


def agenda_day(offset: int) -> dict:
    return agenda_days().get((date.today() + timedelta(days=offset)).isoformat()) or {}


def next_event(pattern: str = "") -> dict | None:
    now = datetime.now().astimezone()
    best = None
    for entry in agenda_days().values():
        for event in entry.get("events") or []:
            try:
                start = datetime.fromisoformat(event["start"]).astimezone()
            except (KeyError, ValueError):
                continue
            if start >= now and (not pattern or re.search(pattern, fold(event.get("title")))):
                if best is None or start < best["start"]:
                    best = {"title": str(event.get("title") or ""), "start": start}
    return best


def notices() -> tuple[int, int]:
    edge = datetime.now().astimezone() - timedelta(hours=24)
    total = waiting = 0
    try:
        lines = (HOME / "notify_cache.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return 0, 0
    for line in lines:
        try:
            row = json.loads(line)
            when = datetime.fromisoformat(row["time"]).astimezone()
        except (ValueError, KeyError, TypeError):
            continue
        if when >= edge:
            total += 1
            waiting += row.get("kind") == "dm" and not row.get("answered")
    return total, waiting


def _gh(*args: str) -> list:
    exe = shutil.which("gh")
    done = subprocess.run([exe or "gh", *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                          timeout=30, creationflags=FLAGS)
    if done.returncode != 0:
        raise RuntimeError("gh failed")
    return json.loads(done.stdout or "[]")


def github() -> dict | None:
    from core.attention import MAX_AGE

    try:
        rows = _gh("api", "notifications")
        pulls = _gh("search", "prs", "--review-requested=@me", "--state=open", "--json", "repository,title,updatedAt")
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return None
    seen, reviews, recent = set(), 0, 0
    edge = datetime.now(timezone.utc) - MAX_AGE
    items = [((r.get("repository") or {}).get("full_name"), (r.get("subject") or {}).get("title"),
              r.get("updated_at"), r.get("reason")) for r in rows]
    items += [((p.get("repository") or {}).get("nameWithOwner"), p.get("title"), p.get("updatedAt"), "review_requested")
              for p in pulls]
    from core import github_inbox

    for repo, title, when, reason in items:
        if github_inbox.blocked(repo, title) or (repo, title) in seen:
            continue
        seen.add((repo, title))
        reviews += reason == "review_requested"
        try:
            fresh = datetime.fromisoformat(str(when).replace("Z", "+00:00")) >= edge
        except ValueError:
            fresh = False
        recent += bool(fresh and reason != "ci_activity" and "workflow run" not in str(title).lower())
    return {"total": len(seen), "reviews": reviews, "recent": recent}


def duet_files(word: str) -> list[str]:
    from core import duet_bridge

    found = []
    for name in (duet_bridge.INBOX, duet_bridge.DONE):
        try:
            folder = duet_bridge._folder(name)
            paths = sorted(folder.iterdir())
        except Exception:
            continue
        for path in paths[-120:]:
            if path.suffix.lower() != ".md":
                continue
            if word in fold(path.stem):
                found.append(path.name)
                continue
            try:
                head = fold(path.read_text(encoding="utf-8", errors="replace")[:400])
            except OSError:
                continue
            if re.search(rf"^(?:type|kind|vrsta|title|tip):.*{word}", "\n".join(head.split(" ---")), re.M):
                found.append(path.name)
    return found


def duet_last() -> datetime | None:
    stamps = []
    try:
        value = json.loads((HOME / "duet_ledger.json").read_text(encoding="utf-8")).get("last_answer")
        if value:
            stamps.append(datetime.fromisoformat(value).astimezone())
    except (OSError, ValueError):
        pass
    return max(stamps) if stamps else None


def springs() -> dict:
    import yaml

    setup = yaml.safe_load((ROOT / "core" / "formula" / "data" / "default.yaml").read_text(encoding="utf-8"))
    return setup["vehicle"]

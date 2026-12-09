import html
import re
import time
from pathlib import Path

HOME = Path.home() / ".vortis"
BRIEFS = HOME / "briefs"
RESULTS = HOME / "results"
REPO = Path(__file__).resolve().parent.parent / "reports"

KINDS = {"brief": BRIEFS, "result": RESULTS, "report": REPO}
MIN_SAVE = 160

ACCENT = "#00d4ff"
INK = "#d8f4ff"


def _title(path: Path) -> str:
    try:
        with path.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                line = line.strip()
                if line.startswith("#"):
                    return line.lstrip("# ").strip()[:80]
                if line:
                    return line[:80]
    except OSError:
        pass
    return path.stem


def catalog(kind: str = "") -> list[dict]:
    out = []
    for name, root in KINDS.items():
        if kind and kind != name:
            continue
        if not root.is_dir():
            continue
        for p in root.glob("*.md"):
            try:
                st = p.stat()
            except OSError:
                continue
            out.append({"kind": name, "name": p.stem, "path": str(p), "mtime": st.st_mtime,
                        "size": st.st_size, "title": _title(p)})
    out.sort(key=lambda r: r["mtime"], reverse=True)
    return out


LATEST = ("", "latest", "last", "newest", "recent", "current", "today", "todays", "today's",
          "danas", "danasnji", "današnji", "najnoviji", "poslednji")
TODAY_WORDS = ("today", "danas", "današ", "danasn")
BRIEF_WORDS = ("brief", "morning", "jutar")


def today() -> str:
    return time.strftime("%Y-%m-%d")


def day(item: dict) -> str:
    """The day a saved document belongs to: the date its name starts with, or
    the day it was last written."""
    m = re.match(r"(\d{4}-\d{2}-\d{2})", item.get("name") or "")
    if m:
        return m.group(1)
    return time.strftime("%Y-%m-%d", time.localtime(item.get("mtime") or 0))


def is_brief_request(query: str, kind: str = "") -> bool:
    q = (query or "").lower()
    return kind == "brief" or any(w in q for w in BRIEF_WORDS)


def wants_current(query: str) -> bool:
    """Does the request mean the current one (today's, the latest), rather than
    a particular older document named by a title word or "yesterday"?"""
    q = (query or "").strip().lower()
    if "yesterday" in q or "juče" in q or "juce" in q or re.search(r"\d{4}-\d{2}-\d{2}", q):
        return False
    words = [w for w in re.split(r"[^\w']+", q) if w]
    rest = [w for w in words if w not in LATEST and not any(b in w for b in BRIEF_WORDS)
            and w not in ("the", "my", "a", "show", "read", "report", "reports", "summary")]
    return not rest or any(t in q for t in TODAY_WORDS)


def find(query: str = "", kind: str = "") -> dict | None:
    items = catalog(kind)
    q = (query or "").strip().lower()
    if not items:
        return None
    if any(t in q for t in TODAY_WORDS):
        now = today()
        pool = [i for i in items if i["kind"] == "brief"] if is_brief_request(q, kind) else items
        for i in pool:
            if day(i) == now:
                return i
    if q in ("", "latest", "last", "newest", "recent"):
        return items[0]
    if "brief" in q or "morning" in q or "jutar" in q:
        briefs = [i for i in items if i["kind"] == "brief"]
        if "yesterday" in q and len(briefs) > 1:
            return briefs[1]
        if briefs:
            return briefs[0]
    words = [w for w in re.split(r"\W+", q) if len(w) > 2]
    best, score = None, 0
    for i in items:
        hay = (i["name"] + " " + i["title"]).lower()
        s = sum(1 for w in words if w in hay)
        if q in hay:
            s += 3
        if s > score:
            best, score = i, s
    return best


def read(path: str, limit: int = 20000) -> str:
    return Path(path).read_text(encoding="utf-8", errors="replace")[:limit]


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s or "result")[:40]


def remember(title: str, text: str) -> str | None:
    text = (text or "").strip()
    if len(text) < MIN_SAVE:
        return None
    try:
        RESULTS.mkdir(parents=True, exist_ok=True)
        path = RESULTS / f"{time.strftime('%Y-%m-%d-%H%M')}-{slug(title)}.md"
        path.write_text(f"# {title}\n\n{text}\n", encoding="utf-8")
        return str(path)
    except OSError:
        return None


def prune(keep: int = 200) -> int:
    if not RESULTS.is_dir():
        return 0
    files = sorted(RESULTS.glob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    removed = 0
    for p in files[keep:]:
        try:
            p.unlink()
            removed += 1
        except OSError:
            pass
    return removed


def _strip(line: str) -> str:
    line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
    return re.sub(r"[*_`#]+", "", line).strip()


def spoken(md: str, limit: int = 900) -> str:
    lines = [ln for ln in md.splitlines()]
    parts, intro = [], []
    for ln in lines:
        if ln.strip().startswith("#") or ln.strip() == "---":
            if intro:
                break
            continue
        if ln.strip():
            intro.append(_strip(ln))
    if intro:
        parts.append(" ".join(intro))
    heads = [_strip(ln) for ln in lines if re.match(r"^#{2,3}\s", ln)]
    if heads:
        parts.append("Sections: " + ", ".join(heads) + ".")
    text = " ".join(parts)
    return text[:limit]


def _inline(text: str) -> str:
    t = html.escape(text, quote=False)
    t = re.sub(r"`([^`]+)`", r'<code style="background:rgba(0,212,255,.12);padding:0 4px;border-radius:3px">\1</code>', t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![*\w])\*([^*\n]+)\*(?!\w)", r"<i>\1</i>", t)
    t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)",
               rf'<span style="color:{ACCENT};text-decoration:underline">\1</span>', t)
    return t


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def _number(text: str):
    m = re.fullmatch(r"\s*[-+]?\d+(?:[.,]\d+)?\s*(%|[A-Za-z€$]{0,4})\s*", text or "")
    if not m:
        return None
    try:
        return float(re.search(r"[-+]?\d+(?:[.,]\d+)?", text).group(0).replace(",", "."))
    except ValueError:
        return None


def _table(rows: list[list[str]]) -> str:
    head, body = rows[0], rows[1:]
    nums = [_number(r[1]) if len(r) > 1 else None for r in body]
    bars = len(head) == 2 and body and all(n is not None for n in nums)
    peak = max([abs(n) for n in nums] + [1e-9]) if bars else 1
    th = "".join(f'<th style="text-align:left;padding:5px 8px;color:{ACCENT}">{_inline(c)}</th>' for c in head)
    trs = []
    for r, n in zip(body, nums):
        tds = "".join(f'<td style="padding:5px 8px;border-top:1px solid rgba(0,212,255,.15)">{_inline(c)}</td>'
                      for c in r)
        if bars:
            width = max(2, int(abs(n) / peak * 100))
            tds += (f'<td style="width:40%;padding:5px 8px;border-top:1px solid rgba(0,212,255,.15)">'
                    f'<div style="height:8px;width:{width}%;background:{ACCENT};border-radius:4px"></div></td>')
        trs.append(f"<tr>{tds}</tr>")
    extra = "<th></th>" if bars else ""
    return (f'<table style="border-collapse:collapse;width:100%;margin:6px 0;font-size:14px">'
            f'<tr>{th}{extra}</tr>{"".join(trs)}</table>')


def _blocks(lines: list[str]) -> str:
    out, i = [], 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            i += 1
            continue
        if s.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:|-]+\|?\s*$", lines[i + 1]):
            rows = [_cells(s)]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            out.append(_table(rows))
            continue
        if re.match(r"^[-*]\s", s) or re.match(r"^\d+[.)]\s", s):
            items = []
            while i < len(lines):
                t = lines[i]
                m = re.match(r"^(\s*)([-*]|\d+[.)])\s+(.*)", t)
                if m:
                    task = re.match(r"^\[( |x|X)\]\s*(.*)", m.group(3))
                    if task:
                        mark = "✅" if task.group(1) in "xX" else "⬜"
                        body = f"{mark} {_inline(task.group(2))}"
                    else:
                        body = _inline(m.group(3))
                    pad = min(len(m.group(1)), 8) * 6
                    num = m.group(2)[0].isdigit()
                    bullet = f'<span style="color:{ACCENT}">{html.escape(m.group(2)) if num else "▸"}</span>'
                    items.append(f'<div style="margin:3px 0 3px {pad}px;display:flex;gap:8px">'
                                 f'{bullet}<div>{body}</div></div>')
                    i += 1
                elif t.strip() and t.startswith("  ") and items:
                    items[-1] = items[-1].replace("</div></div>", " " + _inline(t.strip()) + "</div></div>")
                    i += 1
                else:
                    break
            out.append("".join(items))
            continue
        para = [s]
        i += 1
        while i < len(lines) and lines[i].strip() and not re.match(r"^(\s*[-*]\s|\s*\d+[.)]\s|\s*\||#)", lines[i]):
            para.append(lines[i].strip())
            i += 1
        out.append(f'<p style="margin:6px 0;line-height:1.5">{_inline(" ".join(para))}</p>')
    return "".join(out)


def sections(md: str) -> tuple[str, list[tuple[str, list[str]]]]:
    lead, secs, cur = [], [], None
    for ln in md.splitlines():
        m = re.match(r"^(#{1,3})\s+(.*)", ln)
        if m and len(m.group(1)) >= 2:
            cur = (m.group(2).strip(), [])
            secs.append(cur)
        elif ln.strip() == "---":
            continue
        elif m:
            continue
        elif cur is None:
            lead.append(ln)
        else:
            cur[1].append(ln)
    return "\n".join(lead).strip(), secs


def render(title: str, md: str) -> str:
    lead, secs = sections(md)
    words = len(md.split())
    stats = (f'<div style="display:flex;gap:18px;opacity:.75;font-size:12px;letter-spacing:.08em">'
             f'<span>{len(secs)} SECTIONS</span><span>{words} WORDS</span></div>')
    out = [f'<div style="color:{INK}">{stats}']
    if lead:
        out.append(f'<div style="margin:10px 0;padding:10px 14px;border-left:3px solid {ACCENT};'
                   f'background:rgba(0,212,255,.07);border-radius:4px;font-size:15px">'
                   f'{_blocks(lead.splitlines())}</div>')
    cards = []
    for name, lines in secs:
        cards.append(f'<div style="padding:10px 14px;border:1px solid rgba(0,212,255,.25);'
                     f'border-radius:6px;background:rgba(0,212,255,.04)">'
                     f'<div style="color:{ACCENT};font-weight:700;letter-spacing:.1em;margin-bottom:4px">'
                     f'{html.escape(name.upper())}</div>{_blocks(lines)}</div>')
    if cards:
        out.append('<div style="display:grid;gap:10px;grid-template-columns:repeat(auto-fit,minmax(340px,1fr))">'
                   + "".join(cards) + "</div>")
    elif not lead:
        out.append(_blocks(md.splitlines()))
    out.append("</div>")
    return "".join(out)


def listing(items: list[dict], limit: int = 12) -> str:
    lines = []
    for r in items[:limit]:
        when = time.strftime("%d.%m. %H:%M", time.localtime(r["mtime"]))
        lines.append(f'{r["kind"]}: {r["title"]} ({when})')
    return "\n".join(lines)

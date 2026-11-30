from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

FORMATS = ("pdf", "docx", "html", "md", "txt", "json", "xlsx")
ALIASES = {"word": "docx", "doc": "docx", "markdown": "md", "text": "txt", "web": "html", "htm": "html",
           "excel": "xlsx", "xls": "xlsx"}
CSS = ("body{font:15px/1.55 'Segoe UI',Arial,sans-serif;color:#111;max-width:860px;margin:36px auto;padding:0 24px}"
       "h1{font-size:26px;border-bottom:3px solid #0a7ea4;padding-bottom:6px}h2{font-size:19px;color:#0a5f7a;"
       "margin-top:26px}h3{font-size:16px}table{border-collapse:collapse;width:100%;margin:10px 0}"
       "th,td{border:1px solid #bbb;padding:5px 8px;text-align:left;vertical-align:top}th{background:#e8f4f8}"
       "code{background:#f2f2f2;padding:1px 4px;border-radius:3px}.meta{color:#666;font-size:12px}"
       "@page{margin:18mm}")


def fmt_of(name: str) -> str:
    f = str(name or "pdf").strip().lower().lstrip(".")
    f = ALIASES.get(f, f)
    if f not in FORMATS:
        raise ValueError(f"unknown format {name!r}; use {', '.join(FORMATS)}")
    return f


def documents_dir() -> Path:
    base = Path.home() / "Documents"
    if sys.platform == "win32":
        try:
            import ctypes
            from ctypes import wintypes

            buf = ctypes.create_unicode_buffer(wintypes.MAX_PATH)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:
                base = Path(buf.value)
        except Exception:
            pass
    return base / "Vortis"


def slug(text: str) -> str:
    s = re.sub(r"[^\w\- ]+", "", str(text or "document"), flags=re.UNICODE).strip().replace(" ", "-")
    return (s or "document")[:60]


def _inline(text: str) -> str:
    t = html.escape(text)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<i>\1</i>", t)
    return re.sub(r"\[([^\]]+)\]\((https?://[^)]+)\)", r'<a href="\2">\1</a>', t)


def _plain(text: str) -> str:
    t = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    return re.sub(r"[*`]+", "", t).strip()


def _cells(line: str) -> list[str]:
    return [c.strip() for c in line.strip().strip("|").split("|")]


def blocks(md: str) -> list[dict]:
    out: list[dict] = []
    lines = md.splitlines()
    i = 0
    para: list[str] = []

    def flush():
        if para:
            out.append({"p": " ".join(para)})
            para.clear()

    while i < len(lines):
        ln = lines[i].rstrip()
        s = ln.strip()
        m = re.match(r"^(#{1,4})\s+(.*)", s)
        if m:
            flush()
            out.append({"h": m.group(2).strip(), "level": len(m.group(1))})
        elif s.startswith("|") and i + 1 < len(lines) and re.match(r"^\|?\s*:?-{2,}", lines[i + 1].strip()):
            flush()
            rows = [_cells(s)]
            i += 2
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(_cells(lines[i]))
                i += 1
            out.append({"table": rows})
            continue
        elif re.match(r"^[-*+]\s+", s):
            flush()
            items = []
            while i < len(lines) and re.match(r"^\s*[-*+]\s+", lines[i]):
                items.append(re.sub(r"^\s*[-*+]\s+", "", lines[i]).strip())
                i += 1
            out.append({"bullets": items})
            continue
        elif re.match(r"^\d+[.)]\s+", s):
            flush()
            items = []
            while i < len(lines) and re.match(r"^\s*\d+[.)]\s+", lines[i]):
                items.append(re.sub(r"^\s*\d+[.)]\s+", "", lines[i]).strip())
                i += 1
            out.append({"numbered": items})
            continue
        elif not s or s == "---":
            flush()
        else:
            para.append(s)
        i += 1
    flush()
    return out


def to_html(title: str, md: str) -> str:
    body = []
    for b in blocks(md):
        if "h" in b:
            lvl = min(4, int(b["level"]))
            if lvl == 1 and _plain(b["h"]) == _plain(title):
                continue
            body.append(f"<h{lvl}>{_inline(b['h'])}</h{lvl}>")
        elif "p" in b:
            body.append(f"<p>{_inline(b['p'])}</p>")
        elif "bullets" in b:
            body.append("<ul>" + "".join(f"<li>{_inline(x)}</li>" for x in b["bullets"]) + "</ul>")
        elif "numbered" in b:
            body.append("<ol>" + "".join(f"<li>{_inline(x)}</li>" for x in b["numbered"]) + "</ol>")
        elif "table" in b:
            rows = b["table"]
            head = "".join(f"<th>{_inline(c)}</th>" for c in rows[0])
            rest = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in r) + "</tr>" for r in rows[1:])
            body.append(f"<table><tr>{head}</tr>{rest}</table>")
    stamp = time.strftime("%d.%m.%Y. %H:%M")
    return (f'<!doctype html><html><head><meta charset="utf-8"><title>{html.escape(title)}</title>'
            f"<style>{CSS}</style></head><body><h1>{html.escape(title)}</h1>"
            f'<div class="meta">{stamp}</div>{"".join(body)}</body></html>')


def to_text(md: str) -> str:
    out = []
    for b in blocks(md):
        if "h" in b:
            out.append(("\n" if out else "") + _plain(b["h"]).upper())
        elif "p" in b:
            out.append(_plain(b["p"]))
        elif "bullets" in b:
            out += [f"  - {_plain(x)}" for x in b["bullets"]]
        elif "numbered" in b:
            out += [f"  {n}. {_plain(x)}" for n, x in enumerate(b["numbered"], 1)]
        elif "table" in b:
            out += ["  " + " | ".join(_plain(c) for c in r) for r in b["table"]]
    return "\n".join(out) + "\n"


def _browsers() -> list[str]:
    found = []
    if sys.platform == "win32":
        for base in (os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""),
                     os.environ.get("LOCALAPPDATA", "")):
            for rel in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
                p = Path(base) / rel if base else None
                if p and p.is_file():
                    found.append(str(p))
    for name in ("msedge", "google-chrome", "chromium", "chromium-browser", "chrome"):
        p = shutil.which(name)
        if p:
            found.append(p)
    pw = os.environ.get("VORTIS_PDF_BROWSER")
    if pw and Path(pw).is_file():
        found.insert(0, pw)
    return list(dict.fromkeys(found))


def _pdf_browser(html_path: Path, out: Path) -> bool:
    for exe in _browsers():
        try:
            subprocess.run([exe, "--headless=new", "--disable-gpu", "--no-sandbox", "--no-pdf-header-footer",
                            f"--print-to-pdf={out}", html_path.resolve().as_uri()],
                           capture_output=True, timeout=60,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except (OSError, subprocess.TimeoutExpired):
            continue
        if out.is_file() and out.stat().st_size > 500:
            return True
    return False


def _pdf_plain(title: str, md: str, out: Path) -> None:
    import textwrap

    import matplotlib

    matplotlib.use("Agg")
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.figure import Figure

    lines = [title.upper(), ""]
    for ln in to_text(md).splitlines():
        lines += textwrap.wrap(ln, 92, subsequent_indent="    ") or [""]
    per = 58
    with PdfPages(out) as pdf:
        for start in range(0, max(1, len(lines)), per):
            fig = Figure(figsize=(8.27, 11.69))
            for k, ln in enumerate(lines[start:start + per]):
                fig.text(0.07, 0.95 - k * 0.0155, ln, family="DejaVu Sans Mono", fontsize=8.5,
                         weight="bold" if start == 0 and k == 0 else "normal")
            pdf.savefig(fig)


def _xlsx(title: str, md: str, out: Path) -> None:
    from core.doctools import write_xlsx

    sheets = []
    for n, b in enumerate([b for b in blocks(md) if "table" in b], 1):
        sheets.append({"name": f"Table {n}", "rows": b["table"]})
    if not sheets:
        sheets = [{"name": "Text", "rows": [[ln] for ln in to_text(md).splitlines()]}]
    write_xlsx({"sheets": sheets}, out)


def export(title: str, md: str, fmt: str = "pdf", folder: str | Path | None = None, data=None) -> Path:
    f = fmt_of(fmt)
    folder = Path(folder).expanduser() if folder else documents_dir()
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"{slug(title)}-{time.strftime('%Y%m%d-%H%M')}.{f}"
    if f == "md":
        out.write_text(md if md.lstrip().startswith("#") else f"# {title}\n\n{md}", encoding="utf-8")
    elif f == "txt":
        out.write_text(f"{title.upper()}\n\n" + to_text(md), encoding="utf-8")
    elif f == "html":
        out.write_text(to_html(title, md), encoding="utf-8")
    elif f == "json":
        out.write_text(json.dumps({"title": title, "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                   "markdown": md, "data": data}, indent=2, ensure_ascii=False), encoding="utf-8")
    elif f == "docx":
        from core.doctools import write_docx

        write_docx({"title": title, "blocks": [b for b in blocks(md)
                                               if not ("h" in b and b.get("level") == 1)]}, out)
    elif f == "xlsx":
        _xlsx(title, md, out)
    else:
        page = out.with_suffix(".html")
        page.write_text(to_html(title, md), encoding="utf-8")
        try:
            if not _pdf_browser(page, out):
                _pdf_plain(title, md, out)
        finally:
            try:
                page.unlink()
            except OSError:
                pass
    if not out.is_file() or out.stat().st_size == 0:
        raise RuntimeError(f"the {f} file was not written")
    return out


def open_file(path: str | Path) -> bool:
    p = str(path)
    try:
        if sys.platform == "win32":
            os.startfile(p)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", p])
        else:
            subprocess.Popen(["xdg-open", p])
        return True
    except Exception as e:
        print(f"[Export] could not open {p}: {e}")
        return False

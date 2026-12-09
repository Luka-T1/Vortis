from __future__ import annotations

import re
import sqlite3
import threading
import time
from pathlib import Path

DB = Path.home() / ".vortis" / "recall.db"
_lock = threading.Lock()
_conn: dict = {}
WORD = re.compile(r"\w{2,}", re.UNICODE)


def _db(path: Path | None = None) -> sqlite3.Connection:
    target = Path(path or DB)
    key = str(target)
    if key not in _conn:
        target.parent.mkdir(parents=True, exist_ok=True)
        c = sqlite3.connect(key, check_same_thread=False)
        c.execute("CREATE TABLE IF NOT EXISTS turns(id INTEGER PRIMARY KEY, ts REAL, role TEXT, text TEXT)")
        c.execute("CREATE VIRTUAL TABLE IF NOT EXISTS turns_fts USING fts5("
                  "text, content='turns', content_rowid='id', tokenize='unicode61 remove_diacritics 2')")
        c.execute("CREATE TRIGGER IF NOT EXISTS turns_ai AFTER INSERT ON turns BEGIN "
                  "INSERT INTO turns_fts(rowid, text) VALUES (new.id, new.text); END")
        c.commit()
        _conn[key] = c
    return _conn[key]


def add(role: str, text: str, path: Path | None = None) -> None:
    text = (text or "").strip()
    if not text:
        return
    with _lock:
        c = _db(path)
        c.execute("INSERT INTO turns(ts, role, text) VALUES (?, ?, ?)", (time.time(), role, text))
        c.commit()


def match_expression(query: str) -> str:
    words = WORD.findall(query or "")
    return " OR ".join(f'"{w}"*' for w in words[:12])


def search(query: str, days: int = 0, limit: int = 8, path: Path | None = None) -> list:
    expr = match_expression(query)
    if not expr:
        return []
    sql = ("SELECT t.ts, t.role, t.text FROM turns_fts f JOIN turns t ON t.id = f.rowid "
           "WHERE turns_fts MATCH ?")
    args: list = [expr]
    if days:
        sql += " AND t.ts >= ?"
        args.append(time.time() - int(days) * 86400)
    sql += " ORDER BY bm25(turns_fts), t.ts DESC LIMIT ?"
    args.append(max(1, min(int(limit or 8), 30)))
    with _lock:
        rows = _db(path).execute(sql, args).fetchall()
    return [{"when": time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)), "role": role, "text": text}
            for ts, role, text in rows]


def recent(days: int = 1, limit: int = 40, path: Path | None = None) -> list:
    with _lock:
        rows = _db(path).execute(
            "SELECT ts, role, text FROM turns WHERE ts >= ? ORDER BY ts DESC LIMIT ?",
            (time.time() - int(days) * 86400, limit)).fetchall()
    return [{"when": time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)), "role": role, "text": text}
            for ts, role, text in reversed(rows)]


def format_rows(rows: list) -> str:
    return "\n".join(f"[{r['when']}] {r['role']}: {r['text'][:400]}" for r in rows) or "Nothing found."

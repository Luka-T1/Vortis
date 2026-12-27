from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path
from typing import Callable

LOG = Path.home() / ".vortis" / "usage.jsonl"
ASK_ABOVE = 30000
DAILY_CAP = 150000
CONTEXT_CAP = 22000
WEIGHT = {"opus": 5.0, "sonnet": 1.0, "haiku": 0.3}
GUESS = {
    ("think", "sonnet"): 500,
    ("think", "opus"): 60000,
    ("operate", "sonnet"): 4000,
    ("operate", "opus"): 12000,
    ("talk", "sonnet"): 6000,
    ("talk", "opus"): 60000,
    ("specialist", "sonnet"): 1500,
    ("specialist", "opus"): 60000,
    ("side", "sonnet"): 1500,
    ("side", "opus"): 12000,
}
CONTEXT: dict[str, int] = {}
_lock = threading.Lock()
_rows: list[dict] | None = None

# English stems first; the Serbian stems (analiz, izracun, uporedi, ...) match spoken Serbian requests.
SUBSTANTIVE = re.compile(
    r"analy|calculat|compare|optimi|design|simulat|prove|research|plan|explain|write|"
    r"analiz|izra[cč]un|uporedi|projekt|dizajn|objasni|napi[sš]i|istra[zž]i|dokaz",
    re.IGNORECASE,
)


def factor(model: str) -> float:
    m = str(model or "").lower()
    for key, value in WEIGHT.items():
        if key in m:
            return value
    return 1.0


def family(model: str) -> str:
    m = str(model or "").lower()
    return "opus" if "opus" in m else "haiku" if "haiku" in m else "sonnet"


def cost(usage: dict, model: str = "") -> int:
    u = usage or {}
    raw = (float(u.get("input_tokens") or 0) + float(u.get("cache_creation_input_tokens") or 0)
           + float(u.get("output_tokens") or 0) + 0.1 * float(u.get("cache_read_input_tokens") or 0))
    return int(raw * factor(model))


def context_size(usage: dict) -> int:
    u = usage or {}
    return int(float(u.get("input_tokens") or 0) + float(u.get("cache_creation_input_tokens") or 0)
               + float(u.get("cache_read_input_tokens") or 0))


def _load() -> list[dict]:
    global _rows
    if _rows is None:
        rows: list[dict] = []
        try:
            for line in LOG.read_text(encoding="utf-8").splitlines()[-2000:]:
                try:
                    rows.append(json.loads(line))
                except Exception:
                    pass
        except OSError:
            pass
        _rows = rows
    return _rows


def record(label: str, model: str, usage: dict | None, turns: int = 0, session: str = "") -> int:
    if not usage:
        return 0
    spent = cost(usage, model)
    row = {"t": int(time.time()), "label": label or "chat", "model": family(model), "tokens": spent,
           "context": context_size(usage), "out": int(usage.get("output_tokens") or 0), "turns": int(turns or 0)}
    with _lock:
        _load().append(row)
        if session:
            CONTEXT[session] = row["context"]
        try:
            LOG.parent.mkdir(parents=True, exist_ok=True)
            with LOG.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row) + "\n")
        except OSError:
            pass
    return spent


def average(label: str, model: str) -> int | None:
    fam = family(model)
    vals = [r["tokens"] for r in _load() if r.get("label") == label and r.get("model") == fam][-8:]
    return int(sum(vals) / len(vals)) if len(vals) >= 3 else None


def estimate(label: str, model: str = "sonnet", count: int = 1) -> int:
    fam = family(model)
    known = average(label, fam)
    return int((known if known is not None else GUESS.get((label, fam), 8000)) * max(1, count))


def today() -> dict:
    start = time.time() - 86400
    out: dict[str, int] = {}
    for r in _load():
        if r.get("t", 0) >= start:
            out[r["label"]] = out.get(r["label"], 0) + int(r.get("tokens") or 0)
    return out


def daily_cap() -> int:
    try:
        from core import models

        return max(0, int(models.settings().get("claude_daily_tokens") or DAILY_CAP))
    except Exception:
        return DAILY_CAP


def spent_today() -> int:
    with _lock:
        return sum(today().values())


def over_budget(extra: int = 0) -> bool:
    return spent_today() + max(0, int(extra or 0)) > daily_cap()


def summary() -> str:
    data = today()
    if not data:
        return "No Claude usage has been recorded in the last 24 hours."
    total = sum(data.values())
    parts = ", ".join(f"{k} {v:,}" for k, v in sorted(data.items(), key=lambda kv: -kv[1]))
    return (f"In the last 24 hours Claude used about {total:,} tokens, counted as Sonnet equivalents "
            f"(Opus counts five times): {parts}.")


def pretty(tokens: int) -> str:
    if tokens >= 1000:
        return f"{round(tokens / 1000):,}k"
    return str(tokens)


def stale(session: str) -> bool:
    return CONTEXT.get(session, 0) > CONTEXT_CAP


def banal(text: str, limit: int = 6) -> bool:
    text = str(text or "")
    if len(text.split()) > limit or SUBSTANTIVE.search(text) or re.search(r"\d", text):
        return False
    return True


def gate(label: str, model: str, tokens: int, what: str, run: Callable[[], str],
         approved: bool = False) -> str:
    if over_budget(tokens):
        return run()
    if approved or tokens < ASK_ABOVE:
        return run()
    from core import confirm

    title = f"CLAUDE: about {pretty(tokens)} tokens"
    detail = f"{what[:160]}\nModel: {family(model)}. Say yes to continue or no to cancel."
    queued = confirm.request("claude-tokens", title, detail, run)
    if queued.startswith("[CONFIRMATION_PENDING]"):
        return (f"[CONFIRMATION_PENDING] This will use about {tokens:,} tokens of the user's Claude limit. "
                f"Say ONE short sentence in the user's language: it will cost about {pretty(tokens)} tokens, "
                f"do they want to continue? Do not start it yet and do not call the tool again.")
    return queued


# Spoken yes/no answers. English first; the Serbian words (da, nastavi, potvrdi / ne, nemoj, otkazi, odustani)
# are accepted spoken aliases.
YES = re.compile(r"^(yes|yeah|ok|okay|go ahead|continue|proceed|sure|confirm|da|okej|nastavi|vazi|važi|potvrdi)\W*$", re.I)
NO = re.compile(r"^(no|cancel|stop|never mind|don'?t|ne|nemoj|ne treba|otkazi|otkaži|odustani)\W*$", re.I)


def verdict(text: str) -> bool | None:
    t = " ".join(str(text or "").split())
    if not t or len(t.split()) > 3:
        return None
    if YES.match(t):
        return True
    if NO.match(t):
        return False
    return None

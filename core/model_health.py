from __future__ import annotations

import hashlib
import json
import threading
import time
from pathlib import Path

STORE = Path.home() / ".vortis" / "model_health.json"
LONGEST_REST_S = 2 * 60 * 60
_lock = threading.RLock()
_state: dict | None = None


def _read() -> dict:
    global _state
    if _state is None:
        try:
            data = json.loads(STORE.read_text(encoding="utf-8"))
            models = {str(k): dict(v) for k, v in data["models"].items()}
            _state = {"key": str(data.get("key") or ""), "models": models}
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            _state = {"key": "", "models": {}}
    return _state


def _write() -> None:
    from core.duet_bridge import atomic_write

    try:
        STORE.parent.mkdir(parents=True, exist_ok=True)
        atomic_write(STORE, json.dumps(_read()))
    except OSError as exc:
        print(f"[Models] health not saved: {exc}")


def _row(model: str) -> dict:
    return _read()["models"].get(model) or {}


def _kept(model: str) -> bool:
    return model.startswith("gemini-")


def open_for(key: str) -> dict[str, float]:
    mark = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12] if key else ""
    with _lock:
        state = _read()
        if state["key"] != mark:
            state["key"], state["models"] = mark, {}
            _write()
        now = time.time()
        return {m: min(r["until"] - now, 6 * 60 * 60) for m, r in state["models"].items()
                if float(r.get("until") or 0) > now}


def rested(model: str, seconds: float) -> None:
    if not _kept(model):
        return
    with _lock:
        _read()["models"].setdefault(model, {})["until"] = time.time() + seconds
        _write()


def failed(model: str, base: float) -> float:
    if not _kept(model):
        return base
    with _lock:
        row = _read()["models"].setdefault(model, {})
        row["fails"] = int(row.get("fails") or 0) + 1
        return min(base * 2 ** min(row["fails"] - 1, 8), LONGEST_REST_S)


def answered(model: str) -> None:
    with _lock:
        if _row(model) == {"proven": True}:
            return
        _read()["models"][model] = {"proven": True}
        _write()


def doubtful(model: str) -> bool:
    with _lock:
        row = _row(model)
        return int(row.get("fails") or 0) > (1 if row.get("proven") else 0)


def proven_first(models: list[str]) -> list[str]:
    with _lock:
        return sorted(models, key=lambda m: m.startswith("gemini-") and
                      (doubtful(m) or not _row(m).get("proven")))


def arrange(models: list[str]) -> list[str]:
    later = [m for m in models if doubtful(m)][1:]
    return [m for m in models if m not in later] + later

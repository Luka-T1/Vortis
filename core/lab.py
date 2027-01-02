from __future__ import annotations

import html
import json
import secrets
import threading
import time
from pathlib import Path

PAGES = Path(__file__).resolve().parent.parent / "gui" / "web_hud" / "lab"
HEIGHT = 640

_lock = threading.Lock()
_current: dict = {}


def page(kind: str) -> Path:
    name = "".join(ch for ch in str(kind or "") if ch.isalnum() or ch in "-_")
    path = PAGES / f"{name}.html"
    if not name or not path.is_file():
        raise ValueError(f"no lab page called {kind!r}")
    return path


def _endpoint() -> dict:
    try:
        from core.hud_mirror import mirror

        m = mirror()
        return {"port": m.port, "key": m.key}
    except Exception:
        return {"port": 0, "key": ""}


def open_lab(kind: str, params: dict, meta: dict | None = None) -> dict:
    src = page(kind).read_text(encoding="utf-8")
    if kind == "formula":
        from core.gesture_modes import hands

        hands(True)
    sid = secrets.token_hex(4)
    with _lock:
        _current.clear()
        _current.update(kind=kind, id=sid, params=dict(params), rev=1, telemetry={}, meta=dict(meta or {}),
                        view=[0.0, 0.0, 0.0, 0.0],
                        started=time.time(), commands=[])
    boot = {"id": sid, "kind": kind, "params": params, "rev": 1, "meta": meta or {}, **_endpoint()}
    doc = src.replace("/*BOOT*/null", json.dumps(boot))
    frame = (f'<iframe title="{html.escape(kind)}" srcdoc="{html.escape(doc, quote=True)}" '
             f'style="width:100%;height:{HEIGHT}px;border:0;display:block;background:transparent" '
             f'allow="fullscreen"></iframe>')
    return {"id": sid, "html": frame}


def current() -> dict:
    with _lock:
        return json.loads(json.dumps(_current)) if _current else {}


def set_params(changes: dict) -> dict:
    with _lock:
        if not _current:
            raise RuntimeError("no simulation is open")
        _current["params"].update(changes)
        _current["rev"] += 1
        return dict(_current["params"])


def command(name: str) -> None:
    with _lock:
        if not _current:
            raise RuntimeError("no simulation is open")
        _current["commands"] = (_current["commands"] + [{"n": _current["rev"] + 1, "cmd": name}])[-8:]
        _current["rev"] += 1


def viewing(kind: str = "formula") -> bool:
    with _lock:
        if _current.get("kind") != kind:
            return False
        return time.time() - _current.get("seen", 0.0) < 3.0


def hand(op: str, dx: float, dy: float) -> None:
    with _lock:
        if not _current:
            return
        v = _current["view"]
        if op == "orbit":
            v[0] += dx
            v[1] += dy
        elif op == "zoom":
            v[2] += dx
        elif op == "pan":
            v[3] += dx


def state(sid: str) -> dict:
    with _lock:
        if not _current or _current.get("id") != sid:
            return {"closed": True}
        _current["seen"] = time.time()
        return {"rev": _current["rev"], "params": _current["params"], "commands": _current["commands"],
                "view": _current["view"]}


def receive(payload: dict) -> None:
    sid = str(payload.get("id") or "")
    with _lock:
        if not _current or _current.get("id") != sid:
            return
        tel = payload.get("telemetry")
        if isinstance(tel, dict):
            _current["telemetry"] = {k: v for k, v in list(tel.items())[:24]
                                     if isinstance(v, (int, float, str, bool)) and len(str(v)) < 80}
            _current["telemetry"]["at"] = time.time()
        params = payload.get("params")
        if isinstance(params, dict) and payload.get("from_user"):
            for k, v in params.items():
                if k in _current["params"] and isinstance(v, (int, float)):
                    _current["params"][k] = v


def close(sid: str = "") -> None:
    with _lock:
        if not sid or _current.get("id") == sid:
            _current.clear()

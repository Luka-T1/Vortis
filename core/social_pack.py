"""Daily HUD package: what is new per network, drafts, repo suggestions.

Everything here is read-only. A button only opens an official page, once per click; the
star, follow, reply or message is done by the user there. Network text is escaped in HTML
and is never returned to the model.
"""
from __future__ import annotations

import html
import os
import re
import secrets
import threading
import time
from datetime import datetime
from urllib.parse import urlsplit

from core import github_profile, repo_fix, repo_suggest, send_guard, social_queue, social_state, social_watch

STATE = social_state.HOME / "social_pack.json"
AT_ENV = "VORTIS_SOCIAL_PACK_AT"
WINDOW_HOURS = 6
TOKEN_TTL = 1800.0
SITES = ("github.com", "x.com", "www.instagram.com", "www.linkedin.com", "www.facebook.com", "discord.com")
NOTE = "Samo pregled: zvezdica, praćenje, odgovor ili poruka se rade tek tvojim klikom na samoj stranici."

_lock = threading.RLock()
_actions: dict[str, dict] = {}
_last: dict = {}


def build(now: datetime | None = None, gh=None, http=None, commit: bool = True, suggestions: int = 5) -> dict:
    pack = {"when": (now or datetime.now().astimezone()).isoformat(),
            "networks": social_watch.collect(now, http, commit), "github": {}, "repos": []}
    try:
        pack["github"] = github_profile.check(gh, commit=commit)
    except Exception as exc:
        pack["github"] = {"error": f"GitHub nije dostupan ({type(exc).__name__}); proveri gh auth status."}
    skip = [pack["github"].get("login", "")] if pack["github"].get("login") else []
    try:
        pack["repos"] = repo_suggest.suggest(suggestions, gh, skip_owners=skip, commit=commit)
    except Exception:
        pack["repos"] = []
    try:
        repo_fix.scan(gh, commit=commit)
    except Exception:
        pass
    global _last
    _last = pack
    return pack


def _site_url(url) -> str:
    parts = urlsplit(str(url or ""))
    ok = parts.scheme == "https" and (parts.hostname or "") in SITES and not parts.username
    return str(url) if ok and re.fullmatch(r"[\x21-\x7e]+", str(url)) else ""


def _button(label: str, url: str, now: float) -> str:
    url = _site_url(url)
    if not url:
        return ""
    token = secrets.token_urlsafe(18)
    ident = "w-" + secrets.token_hex(4)
    with _lock:
        for key in [k for k, v in _actions.items() if v["exp"] <= now]:
            _actions.pop(key, None)
        _actions[token] = {"id": ident, "url": url, "exp": now + TOKEN_TTL}
    style = ("style=\"all:unset;cursor:pointer;margin-right:10px;padding:3px 10px;"
             "border:1px solid rgba(89,225,255,.55);font:600 11px 'Chakra Petch',sans-serif;"
             "letter-spacing:.12em;color:#c9d6e2\"")
    return (f'<button {style} data-sq="watch" data-id="{ident}" '
            f'data-token="{html.escape(token, quote=True)}">{html.escape(label)}</button>')


def _e(text) -> str:
    return html.escape(str(text), quote=True)


def render(pack: dict, notice: str = "") -> tuple[str, str]:
    now = time.time()
    parts, lines = [], []
    if notice:
        parts.append(f'<p style="color:#ffb84d"><strong>{_e(notice)}</strong></p>')
    for net in social_watch.NETWORKS:
        label = social_watch.LABELS[net]
        if net == "github":
            parts += _github_html(pack.get("github") or {}, now, lines)
            continue
        entry = (pack.get("networks") or {}).get(net) or {}
        new = entry.get("new") or []
        delta = ", ".join(f"{k} {v:+d}" for k, v in (entry.get("stats_delta") or {}).items())
        parts.append(f"<h3>{_e(label)} - {len(new)} novo ({_e(entry.get('source', ''))})</h3>")
        if entry.get("note"):
            parts.append(f"<p><em>{_e(entry['note'])}</em></p>")
        if delta:
            parts.append(f"<p>Promena: {_e(delta)}</p>")
        for item in new[:6]:
            who = f"{_e(item['who'])}: " if item.get("who") else ""
            parts.append(f"<p>{_e(item['kind'])} - {who}{_e(item['text'])}</p>")
        parts.append("<p>" + _button(f"Otvori {label}", social_watch.HOMES[net], now) + "</p>")
        lines.append(f"{label}: {len(new)} novo")
    parts.append(repo_fix.render(now))
    parts.append("<h3>Predlozi repoa</h3>")
    repos = pack.get("repos") or []
    if not repos:
        parts.append("<p>Nema novih predloga.</p>")
    for repo in repos:
        parts.append(f"<p><strong>{_e(repo['repo'])}</strong> - {_e(repo['reason'])}<br>"
                     f"{_button('Otvori repo', repo['url'], now)}</p>")
        lines.append(f"repo {repo['repo']}")
    parts.append("<h3>Nacrti objava i odgovora</h3>")
    drafts, _ = social_queue.render_package()
    parts.append(drafts)
    parts.append(f"<p><em>{_e(NOTE)}</em></p>")
    return "".join(parts), "\n".join(lines)[:4000]


def _github_html(gh: dict, now: float, lines: list) -> list:
    out = ["<h3>GitHub (gh, samo čitanje)</h3>"]
    if gh.get("error") or "login" not in gh:
        gh = gh if gh.get("error") else {"error": "Nema podataka sa GitHub-a."}
        out.append(f"<p><em>{_e(gh['error'])}</em></p>")
        return out
    out.append(f"<p>{_e(gh.get('login', ''))}: {_e(github_profile.counts(gh))} ({gh.get('followers', 0)} pratilaca)</p>")
    lines.append("GitHub: " + github_profile.counts(gh))
    for repo, count in gh.get("new_stars", []):
        out.append(f"<p>+{int(count)} zvezdica: {_e(repo)} {_button('Otvori', 'https://github.com/' + repo, now)}</p>")
    for who in gh.get("new_followers", []):
        out.append(f"<p>Novi pratilac: {_e(who)} {_button('Otvori profil', 'https://github.com/' + who, now)}</p>")
    for row in gh.get("issues", []) + gh.get("mentions", []):
        out.append(f"<p>{_e(row['kind'])} - {_e(row['repo'])}: {_e(row['title'])} {_button('Otvori', row['url'], now)}</p>")
    for row in gh.get("activity", []):
        out.append(f"<p>{_e(row['type'])} - {_e(row['repo'])} ({_e(row['who'])}) {_button('Otvori', row['url'], now)}</p>")
    for note in gh.get("notes", []):
        out.append(f"<p><em>{_e(note)}</em></p>")
    return out


def _result(ok: bool, message: str, **extra) -> dict:
    return dict({"ok": ok, "message": message}, **extra)


def _real_open(url: str) -> None:
    if send_guard.under_test():
        raise send_guard.SendBlocked("the real browser is disabled while tests run")
    import webbrowser

    webbrowser.open(url, new=2)


def handle_click(payload: dict, now: float | None = None, opener=None) -> dict:
    """One click opens one official page. Nothing else is ever done from here."""
    stamp = time.time() if now is None else now
    if not isinstance(payload, dict) or payload.get("op") != "watch":
        return _result(False, "Nepoznata radnja.")
    if payload.get("source") not in (None, "", "local"):
        return _result(False, "Stranica se otvara samo klikom na ovom računaru, ništa nije otvoreno.")
    with _lock:
        entry = _actions.get(str(payload.get("token") or ""))
        if not entry or entry["id"] != str(payload.get("id") or "") or entry["exp"] <= stamp:
            return _result(False, "Dugme je zastarelo ili iskorišćeno, ništa nije otvoreno. Prikaži pregled ponovo.")
        if send_guard.switch_reason():
            return _result(False, f"Otvaranje je isključeno ({send_guard.FLAG} nije 1), ništa nije otvoreno.")
        if opener is None and send_guard.under_test():
            return _result(False, "Pravi pretraživač je blokiran dok traju testovi, ništa nije otvoreno.")
        url = _site_url(entry["url"])
        if not url:
            return _result(False, "Adresa nije prošla proveru, ništa nije otvoreno.")
        _actions.pop(str(payload.get("token")), None)
    try:
        (opener or _real_open)(url)
    except Exception as exc:
        return _result(False, f"Otvaranje nije uspelo ({type(exc).__name__}).")
    return _result(True, "Stranica je otvorena. Završni klik je tvoj.", url=url)


def _show_default(body: str, text: str) -> None:
    from gui import web_hud

    web_hud.show_doc("Dnevni pregled mreža", tag="MREŽE", html=body, text=text, keep=True)


def show(pack: dict | None = None, notice: str = "", show_fn=None) -> bool:
    body, text = render(pack or _last, notice)
    try:
        (show_fn or _show_default)(body, text)
    except Exception:
        return False
    return True


def spoken(pack: dict) -> str:
    news = [f"{social_watch.LABELS[n]} {len(e.get('new') or [])}" for n, e in (pack.get("networks") or {}).items()]
    gh = pack.get("github") or {}
    head = gh.get("error") or ("GitHub: " + github_profile.counts(gh) if "login" in gh else "GitHub bez podataka")
    return (f"Pregled mreža, ser. Novo: {', '.join(news)}. {head}. "
            f"Predloga repoa: {len(pack.get('repos') or [])}. Detalji su na kartici; sve otvaraš sam klikom.")


def _due(now: datetime) -> str:
    raw = os.environ.get(AT_ENV, "09:00")
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", raw.strip())
    hour, minute = (int(m.group(1)), int(m.group(2))) if m else (9, 0)
    start = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    day = now.date().isoformat()
    if not (start <= now < start.replace(hour=min(23, hour + WINDOW_HOURS))):
        return ""
    return "" if social_state.load(STATE).get("day") == day else day


def tick(now: datetime | None = None, builder=None, show_fn=None, sync: bool = False) -> bool:
    """Once a day: build and show the package. Does nothing under tests unless faked."""
    if builder is None and show_fn is None and send_guard.under_test():
        return False
    moment = now or datetime.now().astimezone()
    with _lock:
        day = _due(moment)
        if not day:
            return False
        social_state.save(STATE, {"day": day})

    def work():
        try:
            pack = (builder or build)(moment)
            show(pack, show_fn=show_fn)
        except Exception:
            pass

    if sync:
        work()
    else:
        threading.Thread(target=work, name="social-pack", daemon=True).start()
    return True

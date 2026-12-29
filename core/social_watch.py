"""Read-only monitoring of X, Instagram, LinkedIn, Facebook, Discord and GitHub.

Sources: the official API when the user stored a token (X, Instagram), GitHub through gh,
and the Windows notifications already cached (core/notify_cache). Nothing is scraped.
A missing token is a normal state with a clear message.
Tokens (config/api_keys.json, kept encrypted by core/secretstore): x_access_token,
instagram_access_token. Text from networks is untrusted data.
"""
from __future__ import annotations

import urllib.error
from datetime import datetime

from core import notify_cache, readonly_guard, social_state

STATE = social_state.HOME / "social_watch.json"
NETWORKS = ("x", "instagram", "linkedin", "facebook", "discord", "github")
LABELS = {"x": "X", "instagram": "Instagram", "linkedin": "LinkedIn", "facebook": "Facebook", "discord": "Discord", "github": "GitHub"}
HOMES = {"x": "https://x.com/notifications", "instagram": "https://www.instagram.com/",
         "linkedin": "https://www.linkedin.com/notifications/", "facebook": "https://www.facebook.com/notifications",
         "discord": "https://discord.com/channels/@me", "github": "https://github.com/notifications"}
TOKEN_KEYS = {"x": "x_access_token", "instagram": "instagram_access_token"}
NO_API = {
    "linkedin": "LinkedIn nema zvanični API za čitanje obaveštenja i poruka ličnog naloga "
                "(pristup traži odobrenje, a poruke su moguće samo u EU/EEA): samo Windows obaveštenja.",
    "facebook": "Facebook Graph API ne daje čitanje obaveštenja ni poruka ličnog naloga "
                "(samo stranice koje vodiš, uz pregled aplikacije): samo Windows obaveštenja.",
    "discord": "Direktne poruke i pomeni: samo Windows obaveštenja. Servere gde je tvoj bot sažima „sažmi Discord“.",
}
NO_TOKEN = {
    "x": "Nema tokena x_access_token. X API je plaćen (krediti po upotrebi), pa su za sada samo Windows obaveštenja.",
    "instagram": "Nema tokena instagram_access_token. Instagram API radi samo za profesionalne naloge, "
                 "lični nalog: samo Windows obaveštenja.",
}
DENIED = {401: "token je odbijen", 402: "plan ili krediti ne dozvoljavaju čitanje", 403: "plan ili dozvole ne dozvoljavaju čitanje",
          429: "ograničenje broja zahteva"}
SEEN_LIMIT = 400


def token_for(net: str) -> str:
    key = TOKEN_KEYS.get(net)
    if not key:
        return ""
    try:
        from memory import config_manager

        return str(config_manager.load_api_keys().get(key) or "").strip()
    except Exception:
        return ""


def _x(token: str, http) -> tuple[list[dict], str, dict]:
    head = {"Authorization": "Bearer " + token}
    me = http("https://api.x.com/2/users/me?user.fields=public_metrics", head).get("data") or {}
    uid = str(me.get("id") or "")
    if not uid.isdigit():
        return [], "X nije vratio nalog", {}
    rows = http(f"https://api.x.com/2/users/{uid}/mentions?max_results=10&tweet.fields=created_at", head).get("data") or []
    items = [{"key": f"x-api-{r.get('id')}", "kind": "pomen", "who": "", "text": social_state.clean(r.get("text")),
              "url": f"https://x.com/i/status/{r.get('id')}" if str(r.get("id")).isdigit() else HOMES["x"]}
             for r in rows if isinstance(r, dict)]
    return items, "", {"followers": int((me.get("public_metrics") or {}).get("followers_count") or 0)}


def _instagram(token: str, http) -> tuple[list[dict], str, dict]:
    row = http("https://graph.instagram.com/me?fields=username,followers_count,media_count",
               {"Authorization": "Bearer " + token})
    return [], "", {"followers": int(row.get("followers_count") or 0), "media": int(row.get("media_count") or 0)}


API = {"x": _x, "instagram": _instagram}


def _note_items(net: str, now) -> list[dict]:
    out = []
    for e in notify_cache.recent(60, now):
        if e.get("app") != net or e.get("kind") == "promo":
            continue
        out.append({"key": "n-" + str(e.get("key")), "kind": e.get("kind") or "obaveštenje",
                    "who": social_state.clean(e.get("who"), 40), "text": social_state.clean(e.get("text"), 80),
                    "url": HOMES[net]})
    return out


def collect(now: datetime | None = None, http=None, commit: bool = True) -> dict:
    """{network: {source, note, items, new, stats}}; 'new' = not seen at the previous check."""
    http = http or readonly_guard.http_get
    with social_state._lock:
        state = social_state.load(STATE)
        seen = {n: list(state.get("seen", {}).get(n, [])) for n in NETWORKS}
        stats_old = state.get("stats", {})
        out, stats_new = {}, {}
        for net in NETWORKS:
            if net == "github":
                continue
            entry = {"source": "obaveštenja", "note": NO_API.get(net, ""), "items": [], "stats": {}}
            token = token_for(net)
            if net in API and not token:
                entry["note"] = NO_TOKEN[net]
            elif net in API:
                try:
                    items, problem, stats = API[net](token, http)
                    entry.update(source="API + obaveštenja", note=problem, stats=stats)
                    entry["items"] += items
                except urllib.error.HTTPError as exc:
                    entry["note"] = f"{LABELS[net]} API: {DENIED.get(exc.code, 'greška ' + str(exc.code))}; samo obaveštenja."
                except (OSError, ValueError, readonly_guard.ReadOnlyViolation) as exc:
                    entry["note"] = f"{LABELS[net]} API nije dostupan ({type(exc).__name__}); samo obaveštenja."
            entry["items"] += _note_items(net, now)
            entry["new"] = [i for i in entry["items"] if i["key"] not in seen[net]]
            old = stats_old.get(net, {})
            entry["stats_delta"] = {k: v - old[k] for k, v in entry["stats"].items() if k in old and v != old[k]}
            stats_new[net] = entry["stats"] or old
            seen[net] = (seen[net] + [i["key"] for i in entry["items"] if i["key"] not in seen[net]])[-SEEN_LIMIT:]
            out[net] = entry
        if commit:
            state.update(seen=seen, stats=stats_new, checked=(now or datetime.now().astimezone()).isoformat())
            social_state.save(STATE, state)
    return out

"""Video suggestions on YouTube by the topics the user saves, kept in one private playlist.

Everything goes through the official YouTube Data API with the user's own sign-in. The code can
search, read its own playlist, make that playlist and add a video to it; there is no call that
likes, comments, subscribes, uploads or removes anything. A suggestion the user removes from the
playlist lowers its topic, one he leaves there raises it.
"""
from __future__ import annotations

import html
import threading
import time

from core import instagram_saved, send_guard, social_state

PATH = social_state.HOME / "youtube_picks.json"
API = "https://www.googleapis.com/youtube/v3/"
TOKEN_URL = "https://oauth2.googleapis.com/token"
AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
SCOPE = "https://www.googleapis.com/auth/youtube"
ID_NAME, SECRET_NAME = "YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET"
TOKEN = "youtube_refresh_token"
PLAYLIST = "Vortis predlozi"
ALLOWED = {("GET", "search"), ("GET", "playlistItems"), ("POST", "playlists"), ("POST", "playlistItems")}
MAX_PICKS = 5
TIMEOUT = 20.0
WAIT = 300

_run = threading.Lock()
_signing = threading.Lock()
_access = {"token": "", "until": 0.0}


class YouTubeError(RuntimeError):
    """The message is for the user and never holds a token or Google's own text."""

    def __init__(self, text: str, code: int = 0):
        super().__init__(text)
        self.code = code


# ---- sign-in ------------------------------------------------------------------------------

def _secret(name: str) -> str:
    from core import models

    return models.secret(name)


def _settings() -> dict:
    from memory import config_manager

    return config_manager.load_api_keys()


def _store(**fields) -> None:
    from memory import config_manager

    config_manager.update_config(**fields)


def _http(method: str, url: str, **kw):
    if send_guard.under_test():
        raise send_guard.SendBlocked("the network is disabled while tests run")
    import httpx

    return httpx.request(method, url, timeout=TIMEOUT, follow_redirects=False, **kw)


def missing() -> list[str]:
    return [n for n in (ID_NAME, SECRET_NAME) if not _secret(n)]


def connected() -> bool:
    return bool(not missing() and _settings().get(TOKEN))


def setup_help() -> str:
    return ("YouTube još nije podešen: na https://console.cloud.google.com napravi projekat, uključi YouTube Data "
            "API v3, napravi OAuth klijent tipa Desktop app i dodaj sebe kao test korisnika, pa u "
            f"~/.vortis/cloud-keys.env upiši {' i '.join(missing())}. Ključ se ne izgovara i ne šalje asistentu.")


def _sign_in() -> str:
    """Google's own page in the browser; the answer returns to this computer only."""
    if send_guard.under_test():
        raise send_guard.SendBlocked("the real browser is disabled while tests run")
    from google_auth_oauthlib.flow import InstalledAppFlow

    flow = InstalledAppFlow.from_client_config(
        {"installed": {"client_id": _secret(ID_NAME), "client_secret": _secret(SECRET_NAME),
                       "auth_uri": AUTH_URL, "token_uri": TOKEN_URL, "redirect_uris": ["http://localhost"]}},
        scopes=[SCOPE])
    done = flow.run_local_server(host="127.0.0.1", port=0, timeout_seconds=WAIT, prompt="consent",
                                 authorization_prompt_message="",
                                 success_message="Mozes da zatvoris ovu stranicu, rezultat je u Vortisu.")
    return str(done.refresh_token or "")


def connect(tell, sign_in=None) -> str:
    if missing():
        return setup_help()
    if not _signing.acquire(blocking=False):
        return "Prijava za YouTube je već otvorena u pretraživaču."

    def work():
        try:
            token = (sign_in or _sign_in)()
            if token:
                _store(**{TOKEN: token})
                _access.update(token="", until=0.0)
                text = "YouTube je povezan."
            else:
                text = "Google nije vratio trajnu prijavu, YouTube nije povezan."
        except Exception as exc:
            text = f"YouTube nije povezan ({type(exc).__name__})."
        finally:
            _signing.release()
        tell(text)

    threading.Thread(target=work, name="youtube-auth", daemon=True).start()
    return "Otvaram Google stranicu za prijavu. Potvrdi je u pretraživaču, imaš pet minuta."


def _token(now: float | None = None) -> str:
    stamp = time.time() if now is None else now
    if _access["token"] and _access["until"] > stamp:
        return _access["token"]
    if not connected():
        raise YouTubeError("YouTube nije povezan, reci: poveži YouTube")
    reply = _http("POST", TOKEN_URL, data={"grant_type": "refresh_token", "refresh_token": _settings()[TOKEN],
                                           "client_id": _secret(ID_NAME), "client_secret": _secret(SECRET_NAME)})
    if reply.status_code in (400, 401):
        raise YouTubeError("prijava za YouTube je istekla, reci: poveži YouTube")
    body = _json(reply) if reply.status_code == 200 else {}
    if not body.get("access_token"):
        raise YouTubeError(f"Google nije potvrdio prijavu ({reply.status_code})")
    _access.update(token=str(body["access_token"]), until=stamp + float(body.get("expires_in") or 0) - 120)
    return _access["token"]


def _json(reply) -> dict:
    try:
        body = reply.json()
    except ValueError:
        body = None
    return body if isinstance(body, dict) else {}


def call(method: str, name: str, params: dict, body: dict | None = None) -> dict:
    if (method, name) not in ALLOWED:
        raise YouTubeError(f"{method} {name} nije dozvoljeno")
    extra = {"json": body} if body is not None else {}
    reply = _http(method, API + name, params=params, headers={"Authorization": "Bearer " + _token()}, **extra)
    if reply.status_code == 200:
        return _json(reply)
    if reply.status_code == 401:
        _access.update(token="", until=0.0)
    reason = {401: "prijava nije prihvaćena", 403: "nema dozvole ili je dnevna kvota potrošena",
              404: "nije pronađeno"}.get(reply.status_code, f"greška {reply.status_code}")
    raise YouTubeError(f"YouTube: {reason}", reply.status_code)


# ---- the playlist and the taste -----------------------------------------------------------

def load() -> dict:
    data = social_state.load(PATH)
    if not isinstance(data.get("picks"), dict):
        data["picks"] = {}
    return data


def _save(data: dict) -> None:
    if not social_state.save(PATH, data):
        raise YouTubeError("predlozi nisu sačuvani na disku")


def _in_playlist(playlist: str) -> set:
    found, page = set(), ""
    for _ in range(20):
        params = {"part": "contentDetails", "playlistId": playlist, "maxResults": 50}
        if page:
            params["pageToken"] = page
        reply = call("GET", "playlistItems", params)
        found |= {str((r.get("contentDetails") or {}).get("videoId") or "") for r in reply.get("items") or []}
        page = reply.get("nextPageToken")
        if not page:
            return found
    raise YouTubeError("plejlista je predugačka da bih je pročitao")


def _refresh(data: dict) -> None:
    """Which suggestions the user kept and which he took out. When the whole playlist is gone
    that says nothing about single videos, so they stay as they were."""
    playlist = data.get("playlist")
    if not playlist:
        return
    try:
        there = _in_playlist(playlist)
    except YouTubeError as exc:
        if exc.code != 404:
            raise
        data["playlist"] = ""
        return
    for video, pick in data["picks"].items():
        if pick.get("playlist") == playlist:
            pick["state"] = "kept" if video in there else "removed"


def _saved_items() -> list[dict]:
    """Saved posts from Instagram and, when that part is installed, from X and LinkedIn."""
    rows = list(instagram_saved.load()["items"].values())
    try:
        from core import saved_posts
    except ImportError:
        return rows
    return rows + list(saved_posts.items())


def taste(data: dict | None = None) -> list[dict]:
    """Topics from strongest to weakest: saved posts, plus kept, minus three per removed suggestion."""
    data = data or load()
    out = {}
    for item in _saved_items():
        if not item.get("topic"):
            continue
        row = out.setdefault(item["topic"], {"topic": item["topic"], "search": item.get("search") or item["topic"],
                                             "saved": 0, "kept": 0, "removed": 0, "last": 0})
        row["saved"] += 1
        row["last"] = max(row["last"], int(item.get("saved") or 0))
    for pick in data["picks"].values():
        if pick.get("topic") in out and pick.get("state") in ("kept", "removed"):
            out[pick["topic"]][pick["state"]] += 1
    for row in out.values():
        row["score"] = row["saved"] + row["kept"] - 3 * row["removed"]
    return sorted(out.values(), key=lambda r: (-r["score"], -r["last"], r["topic"]))


def _reason(row: dict) -> str:
    text = f"sačuvane objave na ovu temu: {row['saved']}"
    return text + (f", zadržani predlozi: {row['kept']}" if row["kept"] else "")


def _search(row: dict, skip: set) -> dict | None:
    reply = call("GET", "search", {"part": "snippet", "type": "video", "q": row["search"], "maxResults": 15,
                                   "order": "relevance", "safeSearch": "moderate"})
    for hit in reply.get("items") or []:
        video = str((hit.get("id") or {}).get("videoId") or "")
        info = hit.get("snippet") or {}
        if len(video) != 11 or video in skip or info.get("liveBroadcastContent") in ("live", "upcoming"):
            continue
        return {"id": video, "title": social_state.clean(html.unescape(str(info.get("title") or "")), 120),
                "channel": social_state.clean(html.unescape(str(info.get("channelTitle") or "")), 60),
                "topic": row["topic"], "why": _reason(row)}
    return None


def suggest(count: int = 2) -> tuple[list[dict], str]:
    """Find videos and put them into the playlist. (added, what went wrong or "")."""
    if not _run.acquire(blocking=False):
        return [], "Predlozi se već prave."
    try:
        return _suggest(max(1, min(MAX_PICKS, int(count))))
    finally:
        _run.release()


def _suggest(count: int) -> tuple[list[dict], str]:
    data = load()
    added = []
    try:
        _refresh(data)
        _save(data)
        rows = [r for r in taste(data) if r["score"] > 0]
        if not rows:
            return [], "Još nema tema: prvo treba obraditi sačuvane objave."
        # The topic suggested longest ago goes first among the strongest ones, so it does not repeat.
        used = {}
        for pick in data["picks"].values():
            used[pick.get("topic")] = max(used.get(pick.get("topic"), 0), pick.get("added") or 0)
        rows = sorted(rows[:max(count, 8)], key=lambda r: used.get(r["topic"], 0))
        for row in rows:
            if len(added) == count:
                break
            pick = _search(row, set(data["picks"]))
            if pick is None:
                continue
            if not data.get("playlist"):
                made = call("POST", "playlists", {"part": "snippet,status"},
                            {"snippet": {"title": PLAYLIST, "description": "Predlozi po temama koje čuvaš."},
                             "status": {"privacyStatus": "private"}})
                if not made.get("id"):
                    raise YouTubeError("YouTube nije napravio plejlistu")
                data["playlist"] = str(made["id"])
                _save(data)
            call("POST", "playlistItems", {"part": "snippet"},
                 {"snippet": {"playlistId": data["playlist"],
                              "resourceId": {"kind": "youtube#video", "videoId": pick["id"]}}})
            data["picks"][pick["id"]] = {**pick, "playlist": data["playlist"], "state": "added",
                                         "added": time.time()}
            added.append(pick)
            _save(data)
    except YouTubeError as exc:
        return added, str(exc)
    except send_guard.SendBlocked:
        raise
    except Exception as exc:
        return added, f"YouTube nije dostupan ({type(exc).__name__}); proveri plejlistu pre novog pokušaja"
    return added, "" if added else "Nema novih videa za tvoje teme."


def report(rows: list[dict], problem: str = "") -> str:
    out = []
    for row in rows:
        out += [f"## {row['title']}", f"{row['channel']}, tema: {row['topic']}",
                f"https://www.youtube.com/watch?v={row['id']}", f"- Zašto: {row['why']}", ""]
    if rows:
        out.append(f"Dodato u privatnu plejlistu {PLAYLIST}. Ono što izbaciš spušta tu temu.")
    if problem:
        out.append(problem)
    return "\n".join(out)


def status() -> str:
    if missing():
        return "YouTube: aplikacija nije podešena"
    if not connected():
        return "YouTube: treba prijava (reci: poveži YouTube)"
    return f"YouTube: povezan, predloženo {len(load()['picks'])} videa"

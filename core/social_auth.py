"""Sign-in to LinkedIn and X so that a click on a card can publish through their official API.

The user makes his own app on the network's developer page and puts its id into
~/.vortis/cloud-keys.env; the sign-in itself happens on the network's page in his browser.
The answer comes back to a small server that listens only on this computer and only while the
sign-in lasts. Tokens go into the settings file (encrypted there, core/secretstore) and only to
the network they belong to. Nothing here returns, prints or logs a token, and a network's own
error text is never passed on.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from core import send_guard

PORT = 8917
WAIT = 300.0
TIMEOUT = 20.0
EARLY = 120.0           # a token this close to its end counts as expired


@dataclass(frozen=True)
class Network:
    name: str
    label: str
    page: str           # where the user makes the app
    authorize: str
    token: str
    scope: str
    redirect: str       # has to be entered in the app exactly like this
    id_name: str
    secret_name: str    # "" when the app has no secret
    steps: str


NETWORKS = {
    "linkedin": Network(
        "linkedin", "LinkedIn", "https://www.linkedin.com/developers/apps",
        "https://www.linkedin.com/oauth/v2/authorization", "https://www.linkedin.com/oauth/v2/accessToken",
        "openid profile w_member_social", f"http://localhost:{PORT}/callback",
        "LINKEDIN_CLIENT_ID", "LINKEDIN_CLIENT_SECRET",
        "napravi aplikaciju, pod Products dodaj 'Share on LinkedIn' i 'Sign In with LinkedIn using OpenID Connect'"),
    "x": Network(
        "x", "X", "https://console.x.com",
        "https://x.com/i/oauth2/authorize", "https://api.x.com/2/oauth2/token",
        "tweet.read tweet.write users.read bookmark.read offline.access", f"http://127.0.0.1:{PORT}/callback",
        "X_CLIENT_ID", "",
        "napravi aplikaciju tipa Native App sa dozvolom Read and write i dopuni kredit"),
}

_lock = threading.Lock()
_refresh_lock = threading.Lock()
_active: dict = {}


class AuthError(RuntimeError):
    """The message is for the user and never holds a token or the network's own text."""


def _env(name: str) -> str:
    from core import models

    return models.secret(name)


def _settings() -> dict:
    from memory import config_manager

    return config_manager.load_api_keys()


def _store(**fields) -> None:
    from memory import config_manager

    config_manager.update_config(**fields)


def _keys(net: str) -> dict:
    return {"access": f"{net}_post_token", "refresh": f"{net}_post_refresh_token",
            "expires": f"{net}_post_expires", "person": f"{net}_post_person"}


def _post(url: str, data: dict):
    if send_guard.under_test():
        raise send_guard.SendBlocked("the network is disabled while tests run")
    import httpx

    return httpx.post(url, data=data, timeout=TIMEOUT, follow_redirects=False)


def _get(url: str, headers: dict):
    if send_guard.under_test():
        raise send_guard.SendBlocked("the network is disabled while tests run")
    import httpx

    return httpx.get(url, headers=headers, timeout=TIMEOUT, follow_redirects=False)


def _browser(url: str) -> None:
    if send_guard.under_test():
        raise send_guard.SendBlocked("the real browser is disabled while tests run")
    import webbrowser

    webbrowser.open(url, new=2)


def missing(net: str) -> list[str]:
    app = NETWORKS[net]
    return [name for name in (app.id_name, app.secret_name) if name and not _env(name)]


def setup_help(net: str) -> str:
    app = NETWORKS[net]
    return (f"{app.label} još nije podešen: na {app.page} {app.steps}, kao adresu za povratak upiši "
            f"{app.redirect}, pa u ~/.vortis/cloud-keys.env dodaj {' i '.join(missing(net))}. "
            "Ključ se ne izgovara i ne šalje asistentu.")


def connected(net: str, now: float | None = None) -> bool:
    """Whether a click can publish without a new sign-in."""
    if net not in NETWORKS:
        return False
    stamp = time.time() if now is None else now
    cfg, keys = _settings(), _keys(net)
    if net == "linkedin" and not cfg.get(keys["person"]):
        return False
    if cfg.get(keys["access"]) and _number(cfg.get(keys["expires"])) - EARLY > stamp:
        return True
    return bool(cfg.get(keys["refresh"]) and _env(NETWORKS[net].id_name))


def _number(value) -> float:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def status(net: str, now: float | None = None) -> str:
    label = NETWORKS[net].label
    stamp = time.time() if now is None else now
    if connected(net, stamp):
        if net == "x":
            return f"{label}: povezan"
        days = int((_number(_settings().get(_keys(net)["expires"])) - stamp) // 86400)
        return f"{label}: povezan, prijava važi još {days} dana"
    if missing(net):
        return f"{label}: aplikacija nije podešena"
    return f"{label}: treba prijava (reci: poveži {label})"


def _save_reply(net: str, reply, now: float) -> str:
    """Check a token reply and store it; returns the access token."""
    label = NETWORKS[net].label
    if reply.status_code != 200:
        raise AuthError(f"{label} je odbio prijavu ({reply.status_code})")
    try:
        body = reply.json()
    except ValueError:
        body = None
    access = body.get("access_token") if isinstance(body, dict) else None
    if not isinstance(access, str) or not access:
        raise AuthError(f"{label} nije vratio token")
    keys = _keys(net)
    fields = {keys["access"]: access, keys["expires"]: now + _number(body.get("expires_in"))}
    if isinstance(body.get("refresh_token"), str) and body["refresh_token"]:
        fields[keys["refresh"]] = body["refresh_token"]
    if net == "linkedin":
        info = _get("https://api.linkedin.com/v2/userinfo", {"Authorization": "Bearer " + access})
        try:
            person = str(info.json().get("sub") or "") if info.status_code == 200 else ""
        except (ValueError, AttributeError):
            person = ""
        if not person.replace("-", "").replace("_", "").isalnum():
            raise AuthError("LinkedIn nije vratio nalog")
        fields[keys["person"]] = person
    _store(**fields)
    return access


def access_token(net: str, now: float | None = None) -> str:
    """A valid access token, refreshed when the network allows it."""
    stamp = time.time() if now is None else now
    app, keys = NETWORKS[net], _keys(net)
    with _refresh_lock:
        cfg = _settings()
        if cfg.get(keys["access"]) and _number(cfg.get(keys["expires"])) - EARLY > stamp:
            return str(cfg[keys["access"]])
        if not cfg.get(keys["refresh"]) or not _env(app.id_name):
            raise AuthError(f"prijava za {app.label} je istekla, reci: poveži {app.label}")
        try:
            reply = _post(app.token, {"grant_type": "refresh_token", "refresh_token": cfg[keys["refresh"]],
                                      "client_id": _env(app.id_name)})
        except send_guard.SendBlocked:
            raise
        except Exception as exc:
            raise AuthError(f"{app.label} nije dostupan ({type(exc).__name__})") from None
        return _save_reply(net, reply, stamp)


def person(net: str) -> str:
    return str(_settings().get(_keys(net)["person"]) or "")


def remember_person(net: str, ident: str) -> None:
    _store(**{_keys(net)["person"]: ident})


def disconnect(net: str) -> None:
    _store(**{name: "" for name in _keys(net).values()})


PAGE = ("<!doctype html><meta charset=utf-8><title>Vortis</title>"
        "<body style=\"font:18px sans-serif;background:#03080c;color:#c9d6e2;padding:60px\">")


def _handler(flow: dict):
    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def do_GET(self):
            parts = urlsplit(self.path)
            query = parse_qs(parts.query)
            state = (query.get("state") or [""])[0]
            if parts.path != "/callback" or not secrets.compare_digest(state.encode(), flow["state"].encode()):
                self.send_error(404)
                return
            flow["code"] = (query.get("code") or [""])[0]
            flow["done"] = True
            body = (PAGE + "<p>Možeš da zatvoriš ovu stranicu, rezultat je u Vortisu.</p>").encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass                            # the address holds the one-time code

    return Handler


def _finish(app: Network, flow: dict) -> str:
    data = {"grant_type": "authorization_code", "code": flow["code"], "client_id": _env(app.id_name),
            "redirect_uri": app.redirect}
    if app.secret_name:
        data["client_secret"] = _env(app.secret_name)
    if flow["verifier"]:
        data["code_verifier"] = flow["verifier"]
    reply = _post(app.token, data)
    remember_person(app.name, "")           # it may be another account than before
    _save_reply(app.name, reply, time.time())
    return f"{app.label} je povezan. Na kartici sa nacrtima sada postoji dugme Objavi direktno."


def _serve(app: Network, flow: dict, server: HTTPServer, tell) -> None:
    try:
        end = time.monotonic() + WAIT
        while not flow["done"] and not flow["stop"] and time.monotonic() < end:
            server.handle_request()
        server.server_close()
        if flow["stop"]:
            return
        if not flow["done"]:
            text = f"Prijava za {app.label} je istekla, ništa nije povezano."
        elif not flow["code"]:
            text = f"Prijava za {app.label} je odbijena, ništa nije povezano."
        else:
            text = _finish(app, flow)
    except AuthError as exc:
        text = f"Povezivanje nije uspelo: {exc}."
    except Exception as exc:
        text = f"Povezivanje za {app.label} nije uspelo ({type(exc).__name__})."
    finally:
        server.server_close()
        with _lock:
            if _active.get("flow") is flow:
                _active.clear()
    try:
        tell(text)
    except Exception:
        pass


def connect(net: str, tell, opener=None) -> str:
    """Open the network's sign-in page. `tell(text)` gets the outcome later, on another thread."""
    app = NETWORKS[net]
    if missing(net):
        return setup_help(net)
    with _lock:
        old = dict(_active)
        _active.clear()
    if old:
        old["flow"]["stop"] = True
        old["thread"].join(3)
    verifier = secrets.token_urlsafe(48) if net == "x" else ""
    flow = {"state": secrets.token_urlsafe(24), "verifier": verifier, "code": "", "done": False, "stop": False}
    query = {"response_type": "code", "client_id": _env(app.id_name), "redirect_uri": app.redirect,
             "scope": app.scope, "state": flow["state"]}
    if verifier:
        digest = hashlib.sha256(verifier.encode()).digest()
        query.update(code_challenge=base64.urlsafe_b64encode(digest).rstrip(b"=").decode(),
                     code_challenge_method="S256")
    try:
        server = HTTPServer(("127.0.0.1", PORT), _handler(flow))
    except OSError:
        return f"Prijava ne može da počne: port {PORT} na ovom računaru je zauzet."
    server.timeout = 1.0
    try:
        (opener or _browser)(app.authorize + "?" + urlencode(query))
    except Exception as exc:
        server.server_close()
        return f"Pretraživač nije otvoren ({type(exc).__name__}), prijava nije počela."
    thread = threading.Thread(target=_serve, args=(app, flow, server, tell), name="social-auth", daemon=True)
    with _lock:
        _active.update(flow=flow, thread=thread)
    thread.start()
    return f"Otvorena je {app.label} stranica za prijavu. Potvrdi je u pretraživaču, imaš pet minuta."

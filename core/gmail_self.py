"""Test mail to the user himself, through Google's official Gmail API.

The permission asked for is gmail.insert: it adds a mail to the user's own mailbox and cannot send
anything to anybody, nor read a single mail. So even a fault here cannot reach another person.
Nothing takes a recipient: the address is the signed-in account's own, asked from Google right
before every use and compared with the one stored at sign-in.

The user makes his own app in Google Cloud and signs in on Google's page. Tokens go only into the
settings file (encrypted there on Windows) and only to Google. Nothing here prints one.
"""
from __future__ import annotations

import base64
import hashlib
import secrets
import time
from email import message_from_bytes, policy
from email.message import EmailMessage
from email.utils import format_datetime, getaddresses, localtime
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

from core import outcome, send_guard

INSERT = "https://www.googleapis.com/auth/gmail.insert"
SCOPE = f"openid email {INSERT}"
AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
WHO = "https://openidconnect.googleapis.com/v1/userinfo"
ADD = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
ID, SECRET, REFRESH, ACCOUNT = "gmail_own_client_id", "gmail_own_client_secret", "gmail_own_token", "gmail_own_account"
WAIT = 300.0
TIMEOUT = 20.0
SETUP = "Gmail is not connected; the user runs: python -m scripts.connect_own gmail"


class GmailError(RuntimeError):
    """The message is for the user and never holds a token or Google's own text."""


def _settings() -> dict:
    from memory import config_manager

    return config_manager.load_api_keys()


def _store(**fields) -> None:
    from memory import config_manager

    config_manager.update_config(**fields)


def _request(method: str, url: str, **kw):
    if send_guard.locked_reason("email"):
        raise send_guard.SendBlocked("Gmail is locked")
    if send_guard.under_test():
        raise send_guard.SendBlocked("the network is disabled while tests run")
    import httpx

    return httpx.request(method, url, timeout=TIMEOUT, follow_redirects=False, **kw)


def _json(method: str, url: str, what: str, **kw) -> dict:
    try:
        reply = _request(method, url, **kw)
        data = reply.json() if reply.status_code == 200 else None
    except send_guard.SendBlocked:
        raise
    except Exception as exc:
        raise GmailError(f"Google did not answer while {what} ({type(exc).__name__})") from None
    if not isinstance(data, dict):
        raise GmailError(f"Google refused {what} (code {reply.status_code}); if it repeats, sign in again")
    return data


def account() -> str:
    """The address stored at sign-in, or "" when Gmail is not connected."""
    try:
        return str(_settings().get(ACCOUNT) or "").strip().lower()
    except Exception:
        return ""


def _check_scope(granted) -> None:
    """Only the permission to add a mail to the own mailbox is accepted. A token
    that could also send or read is refused instead of being used carefully."""
    scopes = set(str(granted or "").split())
    if INSERT not in scopes:
        raise GmailError("the permission to add a mail was not ticked on Google's page")
    if any(("gmail" in s or "mail.google.com" in s) and s != INSERT for s in scopes):
        raise GmailError("Google gave more than the permission to add a mail, so the sign-in was not kept")


def _own_address(access: str) -> str:
    who = _json("GET", WHO, "checking whose mailbox this is", headers={"Authorization": f"Bearer {access}"})
    address = str(who.get("email") or "").strip().lower()
    if who.get("email_verified") is not True or address.count("@") != 1:
        raise GmailError("Google did not confirm the address of the account")
    return address


def _callback(server: HTTPServer, state: str, clock=time.monotonic) -> str:
    until = clock() + WAIT
    server.answer = None
    while server.answer is None and clock() < until:
        server.timeout = max(0.1, until - clock())
        server.handle_request()
    if server.answer is None:
        raise GmailError("nobody signed in within five minutes")
    if not secrets.compare_digest(server.answer.get("state", ""), state):
        raise GmailError("the answer did not belong to this sign-in")
    if not server.answer.get("code"):
        raise GmailError("the sign-in was cancelled on Google's page")
    return server.answer["code"]


class _Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        ours = "state" in query
        if ours:
            self.server.answer = query
        self.send_response(200 if ours else 404)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        if ours:
            self.wfile.write("<p>Gotovo. Vrati se u prozor sa kog si krenuo.</p>".encode())

    def log_message(self, *_args):      # the address holds the sign-in code
        pass


def sign_in(client_id: str, client_secret: str, browser=None) -> str:
    """Opens Google's page, waits for the answer and stores the account. Returns its address."""
    import webbrowser

    verifier = secrets.token_urlsafe(64)
    state = secrets.token_urlsafe(24)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    with HTTPServer(("127.0.0.1", 0), _Handler) as server:
        back = f"http://127.0.0.1:{server.server_port}"
        (browser or webbrowser.open)(AUTH + "?" + urlencode({
            "client_id": client_id, "redirect_uri": back, "response_type": "code", "scope": SCOPE,
            "state": state, "code_challenge": challenge, "code_challenge_method": "S256",
            "access_type": "offline", "prompt": "consent"}))
        code = _callback(server, state)
    got = _json("POST", TOKEN, "the sign-in", data={
        "client_id": client_id, "client_secret": client_secret, "code": code, "code_verifier": verifier,
        "grant_type": "authorization_code", "redirect_uri": back})
    _check_scope(got.get("scope"))
    if not got.get("refresh_token") or not got.get("access_token"):
        raise GmailError("Google did not give a lasting sign-in")
    address = _own_address(got["access_token"])
    _store(**{ID: client_id, SECRET: client_secret, REFRESH: got["refresh_token"], ACCOUNT: address})
    return address


def _access(cfg: dict) -> str:
    got = _json("POST", TOKEN, "renewing the sign-in", data={
        "client_id": cfg.get(ID, ""), "client_secret": cfg.get(SECRET, ""),
        "refresh_token": cfg.get(REFRESH, ""), "grant_type": "refresh_token"})
    _check_scope(got.get("scope"))
    if not got.get("access_token"):
        raise GmailError("Google did not renew the sign-in; sign in again")
    return got["access_token"]


def _build(own: str, subject: str, text: str) -> bytes:
    mail = EmailMessage(policy=policy.SMTP)
    mail["From"] = mail["To"] = own
    mail["Subject"] = " ".join(str(subject or "Vortis").split())[:200]
    mail["Date"] = format_datetime(localtime())
    mail.set_content(str(text))
    return mail.as_bytes()


def recipients(raw: bytes) -> list[str]:
    """Every address the finished mail names, whatever the header."""
    mail = message_from_bytes(raw, policy=policy.default)
    lines = [str(v) for h in ("To", "Cc", "Bcc", "Resent-To", "Resent-Cc", "Resent-Bcc") for v in mail.get_all(h, [])]
    return [address.lower() for _name, address in getaddresses(lines)]


def deliver(text: str, subject: str = "") -> str:
    locked = send_guard.locked_reason("email")
    if locked:
        return outcome.failed("send_message", locked, platform="Gmail")
    cfg = _settings()
    if not (cfg.get(REFRESH) and account()):
        return outcome.failed("send_message", SETUP, platform="Gmail")
    try:
        access = _access(cfg)
        own = _own_address(access)
        if own != account():
            raise GmailError("the signed-in account is not the one stored at sign-in")
        raw = _build(own, subject, text)
        if recipients(raw) != [own]:
            raise GmailError("the mail names somebody besides the user")
        done = _json("POST", ADD, "adding the mail", headers={"Authorization": f"Bearer {access}"}, json={
            "raw": base64.urlsafe_b64encode(raw).decode(), "labelIds": ["INBOX", "UNREAD"]})
    except (GmailError, send_guard.SendBlocked) as exc:
        return outcome.failed("send_message", f"{exc}, nothing was sent", platform="Gmail")
    if not done.get("id"):
        return outcome.unverified("send_message", "Google took the mail but did not confirm it", platform="Gmail")
    return outcome.done("send_message", platform="Gmail", to=own, verified=True)

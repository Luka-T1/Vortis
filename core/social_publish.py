"""The only code that publishes a post: LinkedIn and X, text only, through their official API.

Called by core/social_queue after the user's click on the card with that exact text. It does not
retry: when the answer never arrives, the post may already be public, so the caller is told that
the outcome is unknown.
"""
from __future__ import annotations

import re

from core import send_guard, social_auth

TIMEOUT = 25.0
URLS = {"linkedin": "https://api.linkedin.com/v2/ugcPosts", "x": "https://api.x.com/2/tweets"}
COST = {"x": "X naplaćuje objavu preko API-ja sa tvog kredita (oko 0,015 $, sa linkom oko 0,20 $)."}
REASONS = {400: "tekst nije prihvaćen", 401: "prijava više ne važi, poveži mrežu ponovo",
           402: "na nalogu nema kredita", 403: "nalog ili aplikacija nema dozvolu, ili je tekst već objavljen",
           409: "isti tekst je već objavljen", 422: "tekst nije prihvaćen",
           429: "dostignuto je ograničenje mreže, pokušaj kasnije"}


class NotSent(RuntimeError):
    """Nothing was published; the message is for the user."""


class Unknown(RuntimeError):
    """The request left, but whether the post is public is not known."""


def ready(item: dict) -> bool:
    """Whether this draft can go out directly. Replies, links to a target and media go
    through the network's own page, so nothing is dropped silently."""
    return (item.get("platform") in URLS and item.get("kind") == "post" and not item.get("target")
            and not item.get("media") and social_auth.connected(item["platform"]))


def _request(platform: str, text: str) -> tuple[dict, dict]:
    headers = {"Authorization": "Bearer " + social_auth.access_token(platform)}
    if platform == "x":
        return headers, {"text": text}
    headers["X-Restli-Protocol-Version"] = "2.0.0"
    return headers, {
        "author": "urn:li:person:" + social_auth.person(platform),
        "lifecycleState": "PUBLISHED",
        "specificContent": {"com.linkedin.ugc.ShareContent": {
            "shareCommentary": {"text": text}, "shareMediaCategory": "NONE"}},
        "visibility": {"com.linkedin.ugc.MemberNetworkVisibility": "PUBLIC"},
    }


def _send(url: str, headers: dict, body: dict):
    if send_guard.under_test():
        raise NotSent("prava mreža je blokirana dok traju testovi")
    import httpx

    try:
        return httpx.post(url, headers=headers, json=body, timeout=TIMEOUT, follow_redirects=False)
    except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
        raise NotSent(f"mreža nije dostupna ({type(exc).__name__})") from None
    except httpx.HTTPError as exc:
        raise Unknown(type(exc).__name__) from None


def _link(platform: str, reply) -> str:
    if platform == "linkedin":
        urn = str(reply.headers.get("x-restli-id") or "")
        return f"https://www.linkedin.com/feed/update/{urn}/" if re.fullmatch(r"urn:li:\w+:\d+", urn) else ""
    try:
        ident = str(reply.json()["data"]["id"])
    except (ValueError, KeyError, TypeError):
        return ""
    return f"https://x.com/i/status/{ident}" if ident.isdigit() else ""


def publish(item: dict, sender=None) -> str:
    """Publish one draft and return its address ("" when the network did not give one)."""
    platform = item["platform"]
    reason = send_guard.social_reason(platform)
    if reason:
        raise NotSent(reason)
    if not ready(item):
        raise NotSent("ovaj nacrt ne može direktno, otvori stranicu mreže")
    try:
        headers, body = _request(platform, item["text"])
    except social_auth.AuthError as exc:
        raise NotSent(str(exc)) from None
    reply = (sender or _send)(URLS[platform], headers, body)
    code = reply.status_code
    if code in (200, 201):
        return _link(platform, reply)
    if 400 <= code < 500 and code != 408:
        raise NotSent(REASONS.get(code, "mreža je odbila objavu") + f" ({code})")
    raise Unknown(f"odgovor {code}")

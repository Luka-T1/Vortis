"""One read-only gate for everything Vortis asks of GitHub and the social APIs.

Only GET goes out. A write (POST, PUT, PATCH, DELETE, a GraphQL mutation, a gh
command that changes something) raises ReadOnlyViolation before anything is sent.
Likes, stars, follows, posts and messages are done by the user on the official page.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import urllib.request
from urllib.parse import urlsplit

TIMEOUT = 25
HOSTS = ("api.github.com", "api.x.com", "api.twitter.com", "graph.instagram.com", "discord.com")
GH_SEARCH = ("repos", "issues", "prs", "code", "commits")
FIELD_FLAGS = ("-f", "-F", "--field", "--raw-field")
MUTATION = re.compile(r"\bmutation\b", re.I)


class ReadOnlyViolation(RuntimeError):
    pass


def check_method(method) -> None:
    if str(method or "").upper() != "GET":
        raise ReadOnlyViolation(f"only GET is allowed, not {str(method)[:12]!r}")


def check_graphql(text) -> None:
    value = str(text or "")
    if value.startswith("@") or MUTATION.search(value):
        raise ReadOnlyViolation("GraphQL mutations are not allowed")


def check_request(method, url, body=None) -> str:
    check_method(method)
    if body not in (None, b"", ""):
        raise ReadOnlyViolation("a read request carries no body")
    parts = urlsplit(str(url or ""))
    if parts.scheme != "https" or (parts.hostname or "") not in HOSTS:
        raise ReadOnlyViolation(f"host not allowed: {(parts.hostname or '')[:40]!r}")
    if parts.hostname == "discord.com" and not parts.path.startswith("/api/v10/"):
        raise ReadOnlyViolation("only the bot API of Discord is allowed")
    if "graphql" in parts.path.lower():
        raise ReadOnlyViolation("GraphQL goes only through gh and only as a query")
    return str(url)


def _flag_value(args: list, index: int):
    token = args[index]
    for flag in ("--method", "-X"):
        if token == flag:
            return args[index + 1] if index + 1 < len(args) else ""
        if token.startswith(flag + "=") or (flag == "-X" and token.startswith("-X") and len(token) > 2):
            return token.split("=", 1)[1] if "=" in token else token[2:]
    return None


def check_gh(args) -> list[str]:
    args = [str(a) for a in args]
    if not args:
        raise ReadOnlyViolation("empty gh command")
    head = args[0]
    if head == "auth":
        if args[1:2] != ["status"]:
            raise ReadOnlyViolation("only 'gh auth status' is allowed")
        return args
    if head == "search":
        if args[1:2] and args[1] not in GH_SEARCH:
            raise ReadOnlyViolation(f"gh search {args[1][:20]!r} is not allowed")
        return args
    if head != "api":
        raise ReadOnlyViolation(f"gh {head[:20]!r} is not allowed")
    method, fields, graphql = "", [], False
    for i, token in enumerate(args[1:], 1):
        found = _flag_value(args, i)
        if found is not None:
            method = found.upper()
        if token == "--input" or token.startswith("--input="):
            raise ReadOnlyViolation("--input is not allowed")
        if token in FIELD_FLAGS and i + 1 < len(args):
            fields.append(args[i + 1])
        if token.startswith("graphql") or token.rstrip("/").lower() == "graphql":
            graphql = True
    if method and method != "GET":
        raise ReadOnlyViolation(f"only GET is allowed, not {method[:12]!r}")
    if graphql:
        if not any(f.startswith("query=") for f in fields):
            raise ReadOnlyViolation("a GraphQL call needs a visible query")
        for field in fields:
            check_graphql(field.split("=", 1)[-1])
    elif fields and method != "GET":
        raise ReadOnlyViolation("fields turn gh api into a POST; add -X GET")
    return args


def run_gh(args, runner=None):
    safe = check_gh(args)
    exe = shutil.which("gh")
    if not exe and runner is None:
        raise RuntimeError("gh is not installed")
    run = runner or subprocess.run
    done = run([exe or "gh", *safe], capture_output=True, text=True, encoding="utf-8",
               errors="replace", timeout=TIMEOUT, shell=False)
    if done.returncode != 0:
        raise RuntimeError((done.stderr or "gh failed").strip()[:160])
    return json.loads(done.stdout or "[]")


def http_get(url, headers=None, opener=None):
    check_request("GET", url)
    req = urllib.request.Request(url, headers=dict(headers or {}), method="GET")
    check_method(req.get_method())
    with (opener or urllib.request.urlopen)(req, timeout=TIMEOUT) as resp:
        return json.loads(resp.read().decode("utf-8", "replace") or "{}")

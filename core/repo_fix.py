"""Bug proposals for the user's own GitHub repositories.

Finding bugs is read only (gh api GET through readonly_guard). A proposed fix lives on its own
local branch of a scratch clone. Pushing that branch and opening a DRAFT pull request happens
only on the user's click, bound to the exact commit the user saw; merging is never done here.
Repositories listed in VORTIS_BLOCKED_REPOS and every repository of another owner are refused.
"""
from __future__ import annotations

import hashlib
import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from pathlib import Path
from urllib.parse import quote

from core import github_inbox, readonly_guard, send_guard, social_state

STATE = social_state.HOME / "repo_fixes.json"
CLONES = social_state.HOME / "fixes"
REPO_CAP = 25
ISSUE_CAP = 5
ITEM_LIMIT = 200
PATCH_LIMIT = 60000
TOKEN_TTL = 1800.0
TIMEOUT = 120
BRANCH_PREFIX = "vortis/fix-"
GIT_ALLOWED = ("clone", "fetch", "checkout", "reset", "apply", "add", "commit", "rev-parse", "push", "diff", "status")
FORBIDDEN_PATH = re.compile(r"(^|/)(\.git|\.github/workflows|\.ssh|\.aws)(/|$)|(^|/)\.env|\.pem$|\.key$|id_rsa|secret", re.I)
SLUG = re.compile(r"^[A-Za-z0-9_.\-]+$")
_lock = threading.RLock()
_actions: dict[str, dict] = {}
_account: dict = {}


class FixRefused(RuntimeError):
    pass


def _result(ok: bool, message: str, **extra) -> dict:
    return dict({"ok": ok, "message": message}, **extra)


def _gh_get(*args):
    return readonly_guard.run_gh(args)


def _item_id(kind: str, repo: str, ref) -> str:
    return hashlib.sha1(f"{kind}:{repo}:{ref}".encode()).hexdigest()[:8]


def account() -> dict:
    """The GitHub account gh is signed in with; empty when there is none."""
    if not _account:
        try:
            data = _gh_get("api", "user")
        except Exception:
            return {}
        if isinstance(data, dict) and data.get("login") and data.get("id"):
            _account.update(login=str(data["login"]), id=str(data["id"]))
    return dict(_account)


def eligible(repo: str) -> str:
    """Return a refusal reason, or an empty string when the repository may be touched."""
    owner, _, name = str(repo or "").partition("/")
    mine = account().get("login", "")
    if not mine:
        return "GitHub nalog nije povezan (gh auth login)"
    if owner.lower() != mine.lower() or not SLUG.match(name or "") or "/" in name:
        return "samo repoi naloga " + mine
    if github_inbox.blocked(repo):
        return "ovaj repo je zabranjen"
    return ""


def _load() -> dict:
    data = social_state.load(STATE)
    data.setdefault("items", {})
    return data


def scan(gh=None, commit: bool = True) -> list[dict]:
    """Read only: the latest failed CI run on the default branch and open 'bug' issues per repo."""
    get = gh or _gh_get
    rows = get("api", "user/repos?affiliation=owner&per_page=100&sort=pushed")
    repos = [r for r in rows if isinstance(r, dict) and not r.get("fork") and not r.get("archived")
             and not eligible(str(r.get("full_name") or ""))][:REPO_CAP]
    state = _load()
    found, notes = [], 0
    for repo in repos:
        full, branch = str(repo["full_name"]), str(repo.get("default_branch") or "main")
        try:
            runs = get("api", f"repos/{full}/actions/runs?branch={quote(branch)}&per_page=1").get("workflow_runs") or []
            for run in runs[:1]:
                if run.get("conclusion") == "failure":
                    found.append(("ci", full, run.get("id"), f"CI pada: {run.get('name') or 'workflow'}", run.get("html_url"), branch))
            for issue in get("api", f"repos/{full}/issues?labels=bug&state=open&per_page={ISSUE_CAP}"):
                if isinstance(issue, dict) and "pull_request" not in issue:
                    found.append(("issue", full, issue.get("number"), issue.get("title"), issue.get("html_url"), branch))
        except Exception:
            notes += 1
    fresh = []
    for kind, full, ref, title, url, branch in found:
        ident = _item_id(kind, full, ref)
        if ident in state["items"]:
            continue
        item = {"id": ident, "kind": kind, "repo": full, "ref": str(ref), "title": social_state.clean(title, 120),
                "url": str(url or f"https://github.com/{full}"), "base": branch, "status": "found"}
        state["items"][ident] = item
        fresh.append(item)
    if len(state["items"]) > ITEM_LIMIT:
        for key in list(state["items"])[: len(state["items"]) - ITEM_LIMIT]:
            state["items"].pop(key, None)
    if commit:
        social_state.save(STATE, state)
    return fresh


def items(statuses=("found", "prepared")) -> list[dict]:
    return [i for i in _load()["items"].values() if i.get("status") in statuses]


def find(ref) -> dict | None:
    data, text = _load()["items"], str(ref or "").strip()
    if text in data:
        return data[text]
    live = items()
    if text.isdigit() and 1 <= int(text) <= len(live):
        return live[int(text) - 1]
    return None


def check_patch(patch) -> list[str]:
    """Validate a unified diff and return the paths it touches. Raises FixRefused."""
    if not isinstance(patch, str) or not patch.strip():
        raise FixRefused("prazan zahvat")
    if len(patch) > PATCH_LIMIT:
        raise FixRefused("zahvat je prevelik")
    if "GIT binary patch" in patch or "\x00" in patch:
        raise FixRefused("binarni zahvat nije dozvoljen")
    paths = []
    for line in patch.splitlines():
        if line.startswith(("--- ", "+++ ")):
            raw = line[4:].split("\t")[0].strip().strip('"')
            if raw == "/dev/null":
                continue
            path = raw[2:] if raw[:2] in ("a/", "b/") else raw
            if path.startswith("/") or ".." in path.split("/") or re.match(r"^[A-Za-z]:", path):
                raise FixRefused("putanja van repoa")
            if FORBIDDEN_PATH.search(path):
                raise FixRefused(f"zabranjen fajl: {path[:60]}")
            paths.append(path)
    if not paths:
        raise FixRefused("zahvat nije u formatu diff")
    return sorted(set(paths))


def _git(args, cwd, runner=None):
    args = [str(a) for a in args]
    if not args or args[0] not in GIT_ALLOWED:
        raise FixRefused("git radnja nije dozvoljena")
    if args[0] == "push" and not (len(args) == 4 and args[1:3] == ["-u", "origin"] and re.fullmatch(r"refs/heads/" + re.escape(BRANCH_PREFIX) + r"[0-9a-f]{8}", args[3])):
        raise FixRefused("push je dozvoljen samo za vortis granu")
    exe = shutil.which("git")
    if not exe and runner is None:
        raise RuntimeError("git nije instaliran")
    me = account()
    name = me.get("login", "vortis")
    mail = f"{me['id']}+{name}@users.noreply.github.com" if me else "vortis@localhost"
    run = runner or subprocess.run
    done = run([exe or "git", "-c", f"user.name={name}", "-c", f"user.email={mail}",
                "-c", "commit.gpgsign=false", *args], cwd=str(cwd), capture_output=True, text=True,
               encoding="utf-8", errors="replace", timeout=TIMEOUT, shell=False)
    if done.returncode != 0:
        raise RuntimeError(f"git {args[0]}: " + ((done.stderr or done.stdout or "greška").strip()[:160]))
    return (done.stdout or "").strip()


def prepare(ref, patch: str, title: str = "", body: str = "", runner=None, root: Path | None = None) -> dict:
    """Local only: separate branch in a scratch clone, patch applied and committed. Nothing is pushed."""
    item = find(ref)
    if not item:
        return _result(False, "Ne nalazim tu grešku.")
    reason = eligible(item["repo"])
    if reason:
        return _result(False, f"Odbijeno: {reason}.")
    try:
        paths = check_patch(patch)
    except FixRefused as exc:
        return _result(False, f"Zahvat je odbijen: {exc}.")
    name = item["repo"].split("/", 1)[1]
    base_dir = Path(root) if root else CLONES
    work = base_dir / name
    branch = BRANCH_PREFIX + item["id"]
    try:
        base_dir.mkdir(parents=True, exist_ok=True)
        if not (work / ".git").exists() and runner is None:
            _git(["clone", "--no-tags", f"https://github.com/{item['repo']}.git", name], base_dir)
        elif not (work / ".git").exists():
            _git(["clone", "--no-tags", f"https://github.com/{item['repo']}.git", name], base_dir, runner)
        else:
            _git(["fetch", "origin"], work, runner)
        _git(["checkout", "-B", branch, f"origin/{item['base']}"], work, runner)
        patch_file = work / ".vortis-fix.patch"
        patch_file.write_text(patch if patch.endswith("\n") else patch + "\n", encoding="utf-8", newline="\n")
        try:
            _git(["apply", "--check", patch_file.name], work, runner)
            _git(["apply", patch_file.name], work, runner)
        finally:
            patch_file.unlink(missing_ok=True)
        _git(["add", "-A"], work, runner)
        subject = social_state.clean(title or f"Fix: {item['title']}", 100)
        _git(["commit", "-m", subject], work, runner)
        head = _git(["rev-parse", "HEAD"], work, runner)
    except (FixRefused, RuntimeError, OSError) as exc:
        return _result(False, f"Priprema nije uspela: {str(exc)[:120]}")
    pr_body = social_state.clean(body, 1500) or f"Predlog popravke za: {item['title']}\n\n{item['url']}"
    with _lock:
        data = _load()
        stored = data["items"].get(item["id"], item)
        stored.update({"status": "prepared", "branch": branch, "head": head, "pr_title": subject, "pr_body": pr_body,
                       "work": str(work), "paths": paths})
        data["items"][item["id"]] = stored
        social_state.save(STATE, data)
    return _result(True, f"Popravka je spremna na grani {branch}. Ništa nije poslato; nacrt PR-a šalješ klikom.", id=item["id"], branch=branch)


def issue_token(item: dict, now: float | None = None) -> str:
    stamp = time.time() if now is None else now
    token = secrets.token_urlsafe(18)
    with _lock:
        for key in [k for k, v in _actions.items() if v["exp"] <= stamp]:
            _actions.pop(key, None)
        _actions[token] = {"id": item["id"], "head": item.get("head", ""), "exp": stamp + TOKEN_TTL}
    return token


def publish(payload: dict, now: float | None = None, runner=None) -> dict:
    """Click only: push the prepared branch and open a draft pull request. Never merges."""
    stamp = time.time() if now is None else now
    if not isinstance(payload, dict) or payload.get("source") not in (None, "", "local"):
        return _result(False, "Nacrt PR-a se šalje samo klikom na ovom računaru, ništa nije poslato.")
    with _lock:
        entry = _actions.get(str(payload.get("token") or ""))
        if not entry or entry["id"] != str(payload.get("id") or "") or entry["exp"] <= stamp:
            return _result(False, "Dugme je zastarelo ili iskorišćeno, ništa nije poslato. Prikaži pregled ponovo.")
        if send_guard.switch_reason():
            return _result(False, f"Slanje je isključeno ({send_guard.FLAG} nije 1), ništa nije poslato.")
        if runner is None and send_guard.under_test():
            return _result(False, "Pravi push je blokiran dok traju testovi, ništa nije poslato.")
        _actions.pop(str(payload.get("token")), None)
    item = find(entry["id"])
    if not item or item.get("status") != "prepared":
        return _result(False, "Popravka nije spremna, ništa nije poslato.")
    reason = eligible(item["repo"])
    if reason:
        return _result(False, f"Odbijeno: {reason}.")
    work = Path(item["work"])
    try:
        if _git(["rev-parse", "HEAD"], work, runner) != entry["head"]:
            return _result(False, "Grana se promenila posle prikaza, ništa nije poslato. Prikaži pregled ponovo.")
        branch = item["branch"]
        _git(["push", "-u", "origin", f"refs/heads/{branch}"], work, runner)
        url = _pr_draft(item, work, runner)
    except (FixRefused, RuntimeError, OSError) as exc:
        return _result(False, f"Slanje nije uspelo: {str(exc)[:120]}")
    with _lock:
        data = _load()
        if item["id"] in data["items"]:
            data["items"][item["id"]].update({"status": "published", "pr_url": url})
            social_state.save(STATE, data)
    return _result(True, "Grana je poslata i nacrt PR-a je otvoren. Spajanje je tvoje.", url=url)


def _pr_draft(item: dict, work: Path, runner=None) -> str:
    """gh pr create, always --draft, only for an eligible repo and a vortis branch. Never merges."""
    if eligible(item["repo"]) or not re.fullmatch(re.escape(BRANCH_PREFIX) + r"[0-9a-f]{8}", item.get("branch", "")):
        raise FixRefused("PR nije dozvoljen")
    exe = shutil.which("gh")
    if not exe and runner is None:
        raise RuntimeError("gh nije instaliran")
    args = [exe or "gh", "pr", "create", "--draft", "--repo", item["repo"], "--head", item["branch"], "--base", item["base"],
            "--title", item["pr_title"], "--body", item["pr_body"]]
    done = (runner or subprocess.run)(args, cwd=str(work), capture_output=True, text=True, encoding="utf-8",
                                      errors="replace", timeout=TIMEOUT, shell=False)
    if done.returncode != 0:
        raise RuntimeError("gh pr: " + ((done.stderr or "greška").strip()[:160]))
    out = (done.stdout or "").strip().splitlines()
    url = out[-1] if out else ""
    return url if url.startswith("https://github.com/") else f"https://github.com/{item['repo']}/pulls"


def render(now: float | None = None) -> str:
    """HTML block for the HUD card: findings and, for prepared fixes, the click-to-send button."""
    import html

    stamp = time.time() if now is None else now
    rows = items()
    out = ["<h3>Greške u tvojim repoima</h3>"]
    if not rows:
        out.append("<p>Nema otvorenih grešaka.</p>")
    for n, item in enumerate(rows, 1):
        text = f"<p>{n}. <strong>{html.escape(item['repo'])}</strong> - {html.escape(item['title'])}"
        if item["status"] == "prepared":
            token = issue_token(item, stamp)
            style = ("style=\"all:unset;cursor:pointer;margin-left:10px;padding:3px 10px;border:1px solid rgba(89,225,255,.55);"
                     "font:600 11px 'Chakra Petch',sans-serif;letter-spacing:.12em;color:#c9d6e2\"")
            text += (f" (popravka na grani {html.escape(item['branch'])})"
                     f" <button {style} data-sq=\"fix\" data-id=\"{html.escape(item['id'])}\" "
                     f"data-token=\"{html.escape(token, quote=True)}\">Pošalji nacrt PR-a</button>")
        out.append(text + "</p>")
    return "".join(out)


def handle_click(payload: dict, now: float | None = None, runner=None) -> dict:
    if not isinstance(payload, dict) or payload.get("op") != "fix":
        return _result(False, "Nepoznata radnja.")
    return publish(payload, now, runner)

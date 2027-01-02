import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from core import cloud, duet_home, github_inbox, repo_fix, session_rules
from core.basics import match, plain, service
from core.routines import ownership

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def stranger(tmp_path, monkeypatch):
    monkeypatch.delenv("DUET_DIR", raising=False)
    monkeypatch.delenv("VORTIS_BLOCKED_REPOS", raising=False)
    monkeypatch.setattr(duet_home, "ENV_FILES", ())
    monkeypatch.setattr(ownership, "OWNERS_PATH", tmp_path / "none.json")
    monkeypatch.setattr(session_rules, "language", lambda: "German")


def test_without_duet_vortis_runs_the_routines_itself(stranger):
    assert all(ownership.vortis_runs(r.key) for r in ownership.ROUTINES)
    assert not any("Duet" in e["name"] for e in ownership.entries())


def test_without_duet_the_model_is_not_told_about_it(stranger):
    text = (ROOT / "core" / "prompt.txt").read_text(encoding="utf-8")
    fitted = duet_home.fit_prompt(text)
    assert "[DUET]" in text and "duet" not in fitted.lower()
    names = re.findall(r"^\[[A-Z ]+\]$", text, re.M)
    assert re.findall(r"^\[[A-Z ]+\]$", fitted, re.M) == [n for n in names if n != "[DUET]"]
    assert match.match("koji hakatoni su aktuelni") is None


def test_with_duet_nothing_changes():
    text = (ROOT / "core" / "prompt.txt").read_text(encoding="utf-8")
    assert duet_home.fit_prompt(text) == text
    assert match.match("koji hakatoni su aktuelni").name == "hackathons"


def test_failures_are_told_in_the_language_of_the_user(stranger):
    assert "German" in plain.failed("timeout") and "Serbian" not in plain.failed("timeout")
    assert service.apology("What is the capital of France?").startswith("I cannot")
    assert service.apology("koji je glavni grad Francuske").startswith("Ne mogu")


def test_no_repository_is_hidden_unless_the_user_says_so(stranger, monkeypatch):
    assert not github_inbox.blocked("me/anything")
    monkeypatch.setenv("VORTIS_BLOCKED_REPOS", "secret")
    assert github_inbox.blocked("me/Secret")


def test_fixes_are_refused_without_a_github_account(stranger, monkeypatch):
    monkeypatch.setattr(repo_fix, "_account", {})
    monkeypatch.setattr(repo_fix, "_gh_get", lambda *a: {})
    assert "nije povezan" in repo_fix.eligible("me/tool")


def test_a_server_gets_every_file_it_needs(tmp_path):
    for rel in cloud.MANIFEST:
        target = tmp_path / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / rel, target)
    own = [m for m in cloud.IMPORT_CHECK if m.startswith(("core.", "actions.", "providers."))]
    done = subprocess.run([sys.executable, "-c", cloud._IMPORT_CHECK_CODE, *own], cwd=tmp_path,
                          capture_output=True, text=True, timeout=120)
    assert done.returncode == 0, done.stderr[-600:]


@pytest.fixture
def own_model(monkeypatch):
    from core import gemini, models
    from memory import config_manager
    from providers import registry

    asked = []

    class Mine:
        def complete(self, messages, tools=None, *, timeout=None, temperature=None):
            asked.append(messages[-1]["content"])
            return "Mine answered.", []

    monkeypatch.setattr(config_manager, "get_providers", lambda: {
        "mode": "pipeline", "pipeline": {"llm": "openai_compat"},
        "creds": {"openai_compat": {"base_url": "http://127.0.0.1:9/v1", "model": "mine"}}})
    monkeypatch.setattr(registry, "build", lambda pid, cfg: Mine())
    monkeypatch.setattr(gemini, "api_key", lambda *a, **k: "")
    monkeypatch.setattr(gemini, "_prov_cache", (-1.0, "", False))
    models.reset_cooling()
    return asked


@pytest.mark.parametrize("prompt", ["What is the capital of France?", "Write a python script that sorts files"])
def test_own_model_answers_side_jobs(own_model, prompt):
    from core import models

    reply = models.Cascade(label="t").turn("", [{"role": "user", "text": prompt}], cheap_only=True)
    assert reply["rung"] == models.OWN and reply["text"] == "Mine answered."


def test_typed_text_reaches_the_own_model():
    import asyncio
    from types import SimpleNamespace

    import main

    got = []

    class Session:
        async def send_client_content(self, *, turns, turn_complete=True):
            got.append(turns["parts"][0]["text"])

    app = SimpleNamespace(session=Session(), _engine_caps={"tools": True})
    asyncio.run(main.JarvisLive._send_text(app, "hello"))
    assert got == ["hello"]

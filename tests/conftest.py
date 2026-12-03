import pytest


@pytest.fixture(autouse=True)
def _private_usage_log(tmp_path, monkeypatch):
    from core import usage

    monkeypatch.setattr(usage, "LOG", tmp_path / "usage.jsonl")
    monkeypatch.setattr(usage, "_rows", None)


@pytest.fixture(autouse=True)
def _no_live_machine_checks(monkeypatch):
    from core import models, verify

    monkeypatch.setattr(models, "ollama_installed", lambda base: [])
    monkeypatch.setattr(verify, "after_show", lambda *a, **k: None)

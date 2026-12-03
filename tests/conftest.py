import pytest


@pytest.fixture(autouse=True)
def _private_usage_log(tmp_path, monkeypatch):
    from core import usage

    monkeypatch.setattr(usage, "LOG", tmp_path / "usage.jsonl")
    monkeypatch.setattr(usage, "_rows", None)

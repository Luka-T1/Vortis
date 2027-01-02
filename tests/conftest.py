import pytest


@pytest.fixture(autouse=True)
def _no_real_settings_key(monkeypatch):
    """Off Windows, tests neither make a key in the user's config folder nor ask their keyring."""
    from core import secretstore

    monkeypatch.setattr(secretstore, "os_key", False)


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


@pytest.fixture(autouse=True)
def _private_speed_records(tmp_path, monkeypatch):
    from core import gemini, installed_apps, latency, model_health

    monkeypatch.setattr(latency, "DIR", tmp_path / "metrics")
    monkeypatch.setattr(installed_apps, "STORE", tmp_path / "installed_apps.json")
    monkeypatch.setattr(model_health, "STORE", tmp_path / "model_health.json")
    monkeypatch.setattr(model_health, "_state", None)
    monkeypatch.setattr(gemini, "_recalled", True)


@pytest.fixture(autouse=True)
def _private_home_menu(tmp_path, monkeypatch):
    from core import home_menu

    monkeypatch.setattr(home_menu, "PATH", tmp_path / "home_menu.json")
    monkeypatch.setattr(home_menu, "_MENU", None)


@pytest.fixture(autouse=True)
def _private_modes(tmp_path, monkeypatch):
    from core import modes

    monkeypatch.setattr(modes, "STATE", tmp_path / "mode.json")
    monkeypatch.setattr(modes, "LOG", tmp_path / "mode_log.json")
    monkeypatch.setattr(modes, "_state", None)
    monkeypatch.setattr(modes, "_listeners", [])


@pytest.fixture(autouse=True)
def _routines_owned_here(tmp_path, monkeypatch):
    import json

    from core.routines import ownership

    path = tmp_path / "routine_owners.json"
    path.write_text(json.dumps({r.key: ownership.VORTIS for r in ownership.ROUTINES
                                if r.category == ownership.MOVED}), encoding="utf-8")
    monkeypatch.setattr(ownership, "OWNERS_PATH", path)


@pytest.fixture(autouse=True)
def _duet_linked(tmp_path, monkeypatch):
    monkeypatch.setenv("DUET_DIR", str(tmp_path / "duet"))


@pytest.fixture(autouse=True)
def _clean_last_utterance():
    from core import last_utterance

    last_utterance.clear()
    yield
    last_utterance.clear()


def pytest_collection_modifyitems(items):
    from core import selftests

    for item in items:
        item.add_marker(selftests.area_of_file(item.path.name))

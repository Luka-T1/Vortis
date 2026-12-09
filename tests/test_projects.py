import json

import pytest

from core import projects, undo


@pytest.fixture
def proj(tmp_path, monkeypatch):
    monkeypatch.setattr(projects, "STATE", tmp_path / "state.json")
    monkeypatch.setattr(projects, "BACKUPS", tmp_path / "backups")
    root = tmp_path / "workplace"
    app = root / "Neural-Console"
    (app / "src").mkdir(parents=True)
    (app / "node_modules" / "x").mkdir(parents=True)
    (app / "main.py").write_text(
        "import argparse\n"
        "LEARNING_RATE = 0.001  # step\n"
        "EPOCHS: int = 20\n"
        "API_KEY = 'secret'\n"
        "USE_GPU = False\n"
        "name = 'lower is ignored'\n"
        "p = argparse.ArgumentParser()\n"
        "p.add_argument('--batch-size', type=int, default=32)\n", encoding="utf-8")
    (app / "config.json").write_text(json.dumps({"model": {"layers": 4, "dropout": 0.2, "token": 9},
                                                 "name": "x"}, indent=2), encoding="utf-8")
    (app / "src" / "ui.js").write_text("export const REFRESH_MS = 250;\nconst label = 'x';\n", encoding="utf-8")
    (app / "node_modules" / "x" / "index.js").write_text("const HIDDEN = 1;\n")
    (app / "README.md").write_text("# Neural console\nTrains a small network.\n")
    return root, app


def test_find_by_spoken_name_and_remember(proj):
    root, app = proj
    assert projects.find("neural console", [root]) == app.resolve()
    with pytest.raises(FileNotFoundError):
        projects.find("spaceship", [root])
    projects.remember(app)
    assert projects.find("", [root]) == app and projects.recent() == [str(app)]


def test_params_found_and_secrets_skipped(proj):
    _, app = proj
    names = {p.name: p for p in projects.params(app)}
    assert {"LEARNING_RATE", "EPOCHS", "USE_GPU", "--batch-size", "model.layers", "model.dropout",
            "REFRESH_MS"} <= set(names)
    assert "API_KEY" not in names and "model.token" not in names and "HIDDEN" not in names
    assert names["EPOCHS"].value == 20 and names["--batch-size"].kind == "argparse"
    ov = projects.overview(app)
    assert "main.py" in ov["entry"] and "Neural console" in ov["readme"]


def test_set_python_json_js_with_backup_and_undo(proj):
    _, app = proj
    found = projects.params(app)
    new, saved = projects.set_param(app, projects.pick(found, "learning rate"), "0,01")
    text = (app / "main.py").read_text()
    assert new == 0.01 and "LEARNING_RATE = 0.01  # step" in text
    assert "LEARNING_RATE = 0.001" in open(saved).read()
    projects.set_param(app, projects.pick(found, "USE_GPU"), "da")
    assert "USE_GPU = True" in (app / "main.py").read_text()
    projects.set_param(app, projects.pick(found, "--batch-size"), 64)
    assert "default=64)" in (app / "main.py").read_text()
    projects.set_param(app, projects.pick(found, "model.layers"), "6")
    assert json.loads((app / "config.json").read_text())["model"]["layers"] == 6
    projects.set_param(app, projects.pick(found, "REFRESH_MS"), 100)
    assert "export const REFRESH_MS = 100;" in (app / "src" / "ui.js").read_text()
    for _ in range(5):
        undo.undo_last()
    assert "LEARNING_RATE = 0.001" in (app / "main.py").read_text()
    assert json.loads((app / "config.json").read_text())["model"]["layers"] == 4


def test_bad_values_and_ambiguous_names(proj):
    _, app = proj
    found = projects.params(app)
    with pytest.raises(ValueError):
        projects.set_param(app, projects.pick(found, "USE_GPU"), "maybe")
    with pytest.raises(ValueError):
        projects.set_param(app, projects.pick(found, "EPOCHS"), "many")
    with pytest.raises(KeyError):
        projects.pick(found, "model")
    with pytest.raises(KeyError):
        projects.pick(found, "999")


def test_context_is_bounded(proj):
    _, app = proj
    ctx = projects.context(app, "how does training work", budget=2000)
    assert len(ctx) <= 2000 and "Tunable parameters" in ctx

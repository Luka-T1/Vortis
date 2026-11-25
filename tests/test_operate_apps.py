from core.operate import apps, tools


def test_social_and_mail_are_refused():
    for name in ("instagram", "Gmail", "WhatsApp", "outlook"):
        assert "not opened automatically" in apps.launch({"name": name})


def test_unknown_app_is_not_on_the_list():
    assert "not on the allowed list" in apps.launch({"name": "registry editor"})


def test_aliases_resolve_to_allowed_names():
    assert apps.normalize("Autodesk Inventor") == "inventor"
    assert apps.normalize("VS Code") == "vscode"
    assert apps.normalize("excel") in apps.ALLOWED


def test_tools_expose_launch_and_inventor():
    names = {d["name"] for d in tools.DECLARATIONS}
    assert {"launch_app", "inventor"} <= names
    assert {"launch_app", "inventor"} <= set(tools.HANDLERS)


def test_open_target_refuses_social_urls():
    assert "not opened automatically" in tools.open_target({"target": "https://www.instagram.com/x"})


def test_inventor_tool_passes_params_through(monkeypatch):
    seen = {}

    class Fake:
        def run(self, action, params):
            seen.update(action=action, params=params)
            return "ok"

    monkeypatch.setattr("core.inventor.service.service", lambda: Fake())
    assert apps.inventor({"action": "extrude", "params": {"width": 60}}) == "ok"
    assert seen == {"action": "extrude", "params": {"width": 60}}

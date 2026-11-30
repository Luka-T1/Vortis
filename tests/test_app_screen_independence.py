import sys

from core import lifecycle
from core.hud_state import STATE
from core.inventor.service import InventorService
from core.lifecycle import Registry
from core.operate import apps


class Worker:
    def on_idle(self, fn):
        pass


def fresh(monkeypatch):
    reg = Registry()
    monkeypatch.setattr(lifecycle, "registry", lambda: reg)
    STATE.update(holo=None, doc={"id": 1, "title": "Hackathon"})
    return reg


def test_inventor_update_from_an_older_request_does_not_open_the_part(monkeypatch):
    reg = fresh(monkeypatch)
    svc = InventorService(Worker())
    svc.mesh_version = 3
    reg.user_turn("model a bracket")
    old = reg.new("inventor")
    reg.user_turn("read me the hackathon")
    lifecycle.within(old, svc._publish, "extrude")
    holo = STATE.get("holo")
    assert holo["ver"] == 3 and holo["open"] is False
    assert STATE.get("doc")["title"] == "Hackathon"


def test_inventor_update_for_the_current_request_opens_the_part(monkeypatch):
    reg = fresh(monkeypatch)
    svc = InventorService(Worker())
    svc.mesh_version = 4
    reg.user_turn("model a bracket")
    job = reg.new("inventor")
    lifecycle.within(job, svc._publish, "extrude")
    assert STATE.get("holo")["open"] is True


def test_update_without_a_request_never_opens_a_closed_part(monkeypatch):
    fresh(monkeypatch)
    svc = InventorService(Worker())
    svc.mesh_version = 2
    svc._publish("rotate")
    assert STATE.get("holo")["open"] is False


def test_open_part_keeps_updating_while_other_content_is_shown(monkeypatch):
    fresh(monkeypatch)
    svc = InventorService(Worker())
    STATE.update(holo={"open": True, "auto": True, "ver": 1})
    svc.mesh_version = 5
    svc._publish("fillet")
    assert STATE.get("holo")["open"] is True and STATE.get("holo")["ver"] == 5


def test_launching_an_app_never_touches_the_screen(monkeypatch):
    fresh(monkeypatch)
    calls = []
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(apps.subprocess, "Popen", lambda *a, **k: calls.append(a[0]))
    before = (STATE.get("doc"), STATE.get("holo"))
    assert apps.launch({"name": "excel"}) == "Started excel."
    assert calls and calls[0][-1] == "excel"
    assert (STATE.get("doc"), STATE.get("holo")) == before


def test_hud_toasts_a_result_kept_off_the_screen(monkeypatch):
    import pytest

    web_hud = pytest.importorskip("gui.web_hud")
    reg = fresh(monkeypatch)
    reg.listen(web_hud.kept_off_screen)
    STATE.update(toast=None)
    reg.user_turn("brief")
    job = reg.new("Morning brief")
    reg.start(job)
    job.views.append(("show_content", ("Morning brief", "x"), {}))
    reg.user_turn("hackathon")
    reg.complete(job, "x")
    assert "MORNING BRIEF READY" in STATE.get("toast")["text"]
    STATE.update(toast=None)
    reg.user_turn("weather")
    now = reg.new("Weather")
    reg.start(now)
    now.views.append(("show_content", ("Weather", "x"), {}))
    reg.complete(now, "x")
    assert STATE.get("toast") is None

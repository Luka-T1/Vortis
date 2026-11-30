import html
import json
import sys
import types
import urllib.request

import pytest

from core import hud_mirror, lab, organism
import plugins.simulation as simulation


def test_build_presets_aliases_and_clamp():
    p = organism.build("tumor", {"temp": 99, "drug": "0.4", "nonsense": 3, "cells": 99999})
    assert p["adhesion"] == organism.PRESETS["tumor"]["adhesion"]
    assert p["temperature"] == organism.PARAMS["temperature"]["max"]
    assert p["toxin"] == 0.4 and p["max_cells"] == 4000 and isinstance(p["max_cells"], int)
    with pytest.raises(ValueError):
        organism.clamp("death", float("nan"))
    assert organism.key("Max cells") == "max_cells" and organism.key("x") == ""


def test_temperature_curve_peaks_at_optimum():
    best = organism.temp_factor(37, 37)
    assert best == pytest.approx(1.0)
    assert organism.temp_factor(27, 37) == pytest.approx(0.5)
    assert organism.temp_factor(50, 37) < 0.1


def test_projection_reacts_to_parameters():
    base = organism.build("bacteria")
    grow = organism.project(base, 24)
    assert grow["live"][-1] > 0.8 * base["max_cells"]
    cold = organism.project(organism.build("bacteria", {"temperature": 4}), 24)
    assert cold["live"][-1] < grow["live"][-1] / 3
    poisoned = organism.build("yeast", {"toxin": 1.0, "mutation": 0.0})
    assert organism.project(poisoned, 48)["live"][-1] < 2
    assert "dies out" in organism.describe(poisoned)
    resist = organism.project(organism.build("biofilm"), 48)
    assert resist["resist"][-1] > resist["resist"][0]


def test_lab_frame_and_state_roundtrip(monkeypatch):
    monkeypatch.setattr(lab, "_endpoint", lambda: {"port": 1234, "key": "abc"})
    p = organism.build("yeast")
    o = lab.open_lab("organism", p, {"title": "Yeast", "spec": organism.PARAMS})
    assert o["html"].startswith("<iframe") and 'srcdoc="' in o["html"]
    doc = html.unescape(o["html"].split('srcdoc="', 1)[1].split('" style=', 1)[0])
    boot = json.loads(doc.split("const BOOT=", 1)[1].split("||{id:", 1)[0])
    assert boot["id"] == o["id"] and boot["port"] == 1234 and boot["params"]["temperature"] == 30.0
    assert lab.state("other") == {"closed": True}
    lab.set_params({"toxin": 0.5})
    lab.command("pause")
    st = lab.state(o["id"])
    assert st["rev"] == 3 and st["params"]["toxin"] == 0.5 and st["commands"][-1]["cmd"] == "pause"
    lab.receive({"id": o["id"], "telemetry": {"live": 12, "dead": 3, "hours": 2.5, "junk": [1]}})
    lab.receive({"id": "stale", "telemetry": {"live": 999}})
    lab.receive({"id": o["id"], "params": {"speed": 3.0, "evil": 1}, "from_user": True})
    cur = lab.current()
    assert cur["telemetry"]["live"] == 12 and "junk" not in cur["telemetry"]
    assert cur["params"]["speed"] == 3.0 and "evil" not in cur["params"]
    with pytest.raises(ValueError):
        lab.page("../secrets")
    lab.close()
    assert lab.current() == {}


def test_mirror_serves_lab_state_with_key(tmp_path, monkeypatch):
    monkeypatch.setattr(hud_mirror, "KEY_FILE", tmp_path / "key")
    m = hud_mirror.HudMirror(port=0)
    assert m.start()
    port = m._server.server_address[1]
    try:
        o = lab.open_lab("organism", organism.build(), {})
        url = f"http://127.0.0.1:{port}/lab/state?k={m.key}&id={o['id']}"
        with urllib.request.urlopen(url) as r:
            assert r.headers["Access-Control-Allow-Origin"] == "*"
            assert json.loads(r.read())["rev"] == 1
        body = json.dumps({"id": o["id"], "telemetry": {"live": 7}}).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{port}/lab/telemetry?k={m.key}", data=body,
                                     headers={"Content-Type": "text/plain"}, method="POST")
        urllib.request.urlopen(req).close()
        assert lab.current()["telemetry"]["live"] == 7
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(f"http://127.0.0.1:{port}/lab/state?k=wrong&id={o['id']}")
    finally:
        m.stop()
        lab.close()


@pytest.fixture
def hud(monkeypatch):
    docs = []
    fake = types.SimpleNamespace(STATE={"doc": None}, show_doc=lambda title, **kw: docs.append((title, kw)),
                                 close_doc=lambda: docs.append(("closed", {})))
    gui = types.ModuleType("gui")
    gui.web_hud = fake
    monkeypatch.setitem(sys.modules, "gui", gui)
    monkeypatch.setitem(sys.modules, "gui.web_hud", fake)
    monkeypatch.setattr(lab, "_endpoint", lambda: {"port": 0, "key": ""})
    yield docs
    lab.close()


def test_plugin_start_set_status_control(hud):
    out = simulation.run({"action": "start", "preset": "tumor", "params": "temperature=39, foo=2"})
    assert "tumor" in out.lower() and "foo" in out
    assert hud[0][0].startswith("SIMULATION") and hud[0][1]["tag"] == "SIM"
    assert "Set" in simulation.run({"action": "set", "params": "toxin 0.3"})
    assert lab.current()["params"]["toxin"] == 0.3
    assert "not reported" in simulation.run({"action": "status"})
    lab.receive({"id": lab.current()["id"], "telemetry": {"hours": 5, "live": 40, "dead": 2, "toxin": 0.3,
                                                          "resist": 0.2, "lineages": 4}})
    assert "40 living" in simulation.run({"action": "status"})
    assert simulation.run({"action": "control", "command": "preset:yeast"}) == "Done: preset:yeast."
    assert "must be" in simulation.run({"action": "control", "command": "explode"})
    assert "Prediction" in simulation.run({"action": "predict", "hours": 10})
    assert "Unknown preset" in simulation.run({"action": "start", "preset": "dragon"})
    assert "Closed" in simulation.run({"action": "stop"})
    assert "No simulation" in simulation.run({"action": "status"})

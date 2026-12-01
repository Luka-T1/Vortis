import pytest

from core import appmenu, revolver


class FakeState:
    def __init__(self):
        self.data = {}

    def update(self, **fields):
        self.data.update(fields)

    def get(self, key, default=None):
        return self.data.get(key, default)


@pytest.fixture
def state(monkeypatch):
    st = FakeState()
    monkeypatch.setitem(revolver.HOOKS, "state", st)
    return st


def test_every_revolver_passes_the_rules():
    assert revolver.check() == []


def test_every_key_round_parses():
    for _, chambers in revolver.REVOLVERS.values():
        for c in chambers:
            for r in c.rounds:
                if r.kind == "key":
                    assert appmenu.parse(r.arg)


def test_check_catches_rounds_that_close_or_launch(monkeypatch):
    bad = (revolver.Chamber("x", "X", (revolver.Round("close", "CLOSE", "key", "alt+f4"),
                                       revolver.Round("new", "NEW", "inventor", ("new_part", {})))),)
    monkeypatch.setitem(revolver.REVOLVERS, "bad", ("BAD", bad))
    problems = revolver.check()
    assert any("alt+f4" in p for p in problems)
    assert any("new_part" in p for p in problems)


def test_inventor_has_six_chambers_for_modelling():
    p = revolver.payload("inventor")
    assert p["title"] == "INVENTOR"
    assert [c["label"] for c in p["chambers"]] == ["VIEW", "PLAN", "SHAPE", "MEASURE", "REF", "OUT"]
    assert "plan.hole" in revolver.labels("inventor")


def test_unknown_app_gets_the_default_revolver():
    assert revolver.payload("nothing")["title"] == "APP"


def test_find_and_unknown_items():
    assert revolver.find("inventor", "plan.hole").label == "HOLE"
    assert revolver.find("inventor", "plan.nothing") is None
    assert revolver.fire("inventor", "nothing") is None


def test_holo_round_sends_a_tool_and_opens_the_hologram(state):
    out = revolver.fire("inventor", "plan.hole")
    assert out == "HOLE ON THE HOLOGRAM"
    tool = state.data["holo_tool"]
    assert tool["tool"] == "plan" and tool["plan"] == "hole" and tool["n"] >= 1
    assert state.data["holo"]["open"] is True


def test_snap_cycles_through_grid_steps(state):
    steps = [state.data["holo_tool"]["step"] for _ in range(4) if revolver.fire("inventor", "ref.snap")]
    assert sorted(steps) == sorted(revolver.SNAP_STEPS)


def test_material_round_cycles_materials(monkeypatch):
    seen = []

    class Svc:
        last = {}

        def run(self, action, params):
            seen.append((action, params.get("material")))
            return "ok"

    import core.inventor.service as service

    monkeypatch.setattr(service, "service", lambda: Svc())
    monkeypatch.setattr(revolver, "_material", [-1])
    for _ in range(5):
        revolver.fire("inventor", "measure.material")
    assert [m for _, m in seen] == ["al7075", "ti64", "cfrp", "steel4340", "al7075"]


def test_image_round_uses_the_newest_picture_and_the_part_width(monkeypatch, tmp_path):
    old, new = tmp_path / "a.png", tmp_path / "b.jpg"
    old.write_bytes(b"x")
    new.write_bytes(b"y")
    import os

    os.utime(old, (1, 1))
    calls = []

    class Svc:
        last = {"size_mm": [120.0, 60.0, 8.0]}

        def run(self, action, params):
            calls.append((action, params))
            return "placed"

    import core.inventor.service as service

    monkeypatch.setattr(service, "service", lambda: Svc())
    monkeypatch.setattr(revolver, "newest_image", lambda dirs=None: revolver.Path(new))
    assert revolver.fire("inventor", "ref.image") == "placed"
    assert calls == [("image", {"path": str(new), "on": "top", "width": 120.0})]
    assert revolver.newest_image([tmp_path]) == new


def test_trace_asks_the_assistant(monkeypatch, tmp_path):
    said = []
    monkeypatch.setitem(revolver.HOOKS, "say", said.append)
    monkeypatch.setattr(revolver, "newest_image", lambda dirs=None: tmp_path / "s.png")
    assert revolver.fire("inventor", "ref.trace") == "READING THE PICTURE"
    assert "s.png" in said[0] and "Wait for my yes" in said[0]


def test_view_round_moves_inventor_and_the_hologram(monkeypatch, state):
    views = []

    class Svc:
        def view_command(self, name):
            views.append(name)

    import core.inventor.service as service

    monkeypatch.setattr(service, "service", lambda: Svc())
    assert revolver.fire("inventor", "view.top") == "VIEW TOP"
    assert views == ["top"]
    assert state.data["holo_tool"]["view"] == "top"


def test_install_feeds_the_hud_hooks(monkeypatch, state):
    class Radial:
        source = handler = None

    fired = []
    monkeypatch.setattr(revolver, "current_kind", lambda: "inventor")
    monkeypatch.setattr(revolver, "_fire_and_tell", lambda kind, item: fired.append((kind, item)))
    r = Radial()
    revolver.install(r, say=print)
    title, labels = r.source()
    assert title == "INVENTOR" and "out.undo" in labels
    assert state.data["revolver"]["app"] == "inventor"
    assert r.handler("out.undo") is True
    assert r.handler("INVENTOR") is False
    import time

    for _ in range(50):
        if fired:
            break
        time.sleep(0.01)
    assert fired == [("inventor", "out.undo")]


def test_home_revolver_lists_apps_then_their_functions(monkeypatch):
    from core import gesture_modes

    monkeypatch.setattr(gesture_modes.router(), "mode", "hud")
    assert revolver.current_kind() == "home"
    chambers = [c["label"] for c in revolver.payload("home")["chambers"]]
    assert chambers[:2] == ["VORTIS", "INVENTOR"] and "EXCEL" in chambers
    assert revolver.hud_item("home", "vortis.camera") == "CAMERA"
    assert revolver.hud_item("home", "inventor.open") == "INVENTOR"
    assert revolver.hud_item("home", "excel.open") is None
    assert revolver.handle("vortis.camera") is False


def test_app_round_opens_the_app_before_sending_keys(monkeypatch):
    from actions import open_app
    from core import appmenu

    launched, sent = [], []
    monkeypatch.setattr(open_app, "_launch_windows", lambda name: launched.append(name) or True)
    monkeypatch.setattr(appmenu, "current", lambda: "default")
    monkeypatch.setattr(appmenu, "send", lambda combo: sent.append(combo) or True)
    monkeypatch.setattr(revolver, "APP_WAIT", 0)
    assert revolver.fire("home", "excel.open") == "OPENING EXCEL"
    assert revolver.fire("home", "excel.save") == "SAVE"
    assert launched == ["excel", "excel"] and sent == ["ctrl+s"]

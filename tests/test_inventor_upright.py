"""The upright plan from a setup, and its voice command, without Inventor; the live build is scripts/inventor_upright.py."""
import copy

import pytest

from core.formula import setup as setups, voice
from core.formula.desk import Desk
from core.inventor import upright
from core.inventor.ops import ModelError

POINTS = setups.load()


@pytest.mark.parametrize("axle", ["front", "rear"])
def test_every_joint_gets_a_bore_and_a_named_point_at_its_setup_place(axle):
    steps = upright.plan(POINTS[axle], axle)
    marks = {p["name"]: p["at"] for a, p in steps if a == "work" and p["kind"] == "point"}
    assert marks == {f"{axle}_{j}": list(POINTS[axle][j]) for j in (upright.CENTER, *upright.JOINTS)}
    circles = {p["ops"][0]["name"]: p["ops"][1] for a, p in steps if a == "sketch" and p["ops"][1]["op"] == "circle"}
    for j in upright.JOINTS:
        bore = circles[f"sk_bore_{j}"]
        assert (bore["center"][0], bore["center"][2], bore["diameter"]) == (POINTS[axle][j][0], POINTS[axle][j][2], 10.0)


def test_boss_holds_the_whole_joint_along_y():
    steps = dict((p["name"], p) for a, p in upright.plan(POINTS["front"], "front") if "name" in p)
    start, y = steps["pl_boss_ubj"]["distance"], POINTS["front"]["ubj"][1]
    assert start <= y - 10 and start + steps["boss_ubj"]["distance"] >= y + 10


@pytest.mark.parametrize("given", [{"joint_bore": 30}, {"bearing_bore": 80}, {"plate": 0}, {"nepoznato": 5}])
def test_impossible_sizes_are_refused(given):
    with pytest.raises(ModelError):
        upright.plan(POINTS["front"], "front", given)


def test_joint_inside_the_bearing_is_refused():
    p = copy.deepcopy(POINTS["front"])
    p["lbj"] = [0, 570, 180]
    with pytest.raises(ModelError, match="too close"):
        upright.plan(p, "front")


def test_command_builds_the_named_axle_and_names_the_assumptions(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(upright, "from_setup", lambda app, setup, axle: calls.append(axle) or {
        "checks": [{}] * 78, "sizes": dict(upright.SIZES), "volume_mm3": 182657.9})
    d = Desk(home=tmp_path)
    d.inventor = lambda job, launch=False, timeout=None: job(None)
    said = d.command("napravi zadnji uspravnik")
    assert calls == ["rear"] and said.startswith("Zadnji") and "pretpostavke" in said and "nije proveren na čvrstoću" in said
    assert voice.parse("napravi uspravnik") == {"op": "upright", "axle": "front"}

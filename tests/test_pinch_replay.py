"""Replays synthetic hands (tests/pinch_sim.py) through the real Router and the HUD.

Three layers: the router payloads feeding a faithful Python model of the HUD
(scripts/pinch_bench.py, also able to run the old code), the same payloads fed to
the real hud.html in Chromium for a subset, and the desktop air mouse with a fake
mouse that never touches the real one. Seeds 2000+ were not used to choose any
threshold.
"""
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tests"))

import pinch_bench as bench  # noqa: E402
import pinch_sim as sim  # noqa: E402

HUD = ROOT / "gui" / "web_hud" / "hud.html"
SEEDS = sim.HELD_OUT_SEEDS[:4]
NEVER_ACT = ("pinch_outside", "lost_long", "lost_at_release", "blip", "teleport", "other_hand", "fist_thumb",
             "fist_during_pinch", "resting", "wave", "tremor_edge_close")


@pytest.fixture(scope="module")
def tallies():
    return {w: bench.evaluate(SEEDS, w) for w in ("new", "old")}


@pytest.mark.parametrize("name", NEVER_ACT)
def test_no_false_click_when_the_user_did_not_release_on_an_item(name):
    t = bench.evaluate(SEEDS, "new", scenarios=(name,))
    assert t.false == 0 and t.wrong == 0, t.fails[:3]


@pytest.mark.parametrize("name", ("pinch_item", "pinch_item_slow", "open_shift", "lost_brief"))
def test_release_runs_the_item_that_was_under_the_pointer(name):
    t = bench.evaluate(SEEDS, "new", scenarios=(name,))
    assert t.wrong == 0 and t.false == 0, t.fails[:3]
    assert t.missed <= 0.03 * t.runs, t.fails[:3]


def test_a_quick_tap_in_the_centre_does_not_run_an_item():
    t = bench.evaluate(SEEDS, "new", scenarios=("quick_tap", "pinch_centre"))
    assert t.false == 0 and t.wrong == 0, t.fails[:3]


def test_overall_the_new_behaviour_has_no_false_clicks_and_beats_the_old_one(tallies):
    new, old = tallies["new"], tallies["old"]
    assert new.false == 0, new.fails[:3]
    assert new.wrong <= 0.01 * new.runs, new.fails[:5]
    assert new.missed <= 0.03 * new.runs
    assert old.false > 10 and old.wrong > 5
    assert new.row()["median_ms"] < 150 and new.row()["p95_ms"] < 250


@pytest.mark.parametrize("fps", sim.FPS)
def test_frame_rate_does_not_change_the_outcome(fps):
    t = bench.evaluate(SEEDS, "new", scenarios=("pinch_item", "pinch_outside", "fist_during_pinch"), fps_list=(fps,))
    assert t.false == 0 and t.wrong == 0 and t.missed == 0, t.fails[:3]


def test_air_mouse_never_clicks_for_gestures_that_are_not_a_pinch_release():
    t = bench.evaluate(SEEDS, "new", desktop=True, scenarios=("fist_thumb", "fist_during_pinch", "resting", "wave", "blip"))
    assert t.false == 0, t.fails[:3]


def test_air_mouse_teleport_is_a_known_gap_only_for_jumps_under_the_speed_limit():
    """A jump of under about 1.5 palms between two frames looks like a fast flick and is not cancelled."""
    t = bench.evaluate(SEEDS, "new", desktop=True, scenarios=("teleport",))
    assert t.false <= 0.1 * t.runs, t.fails[:3]


def test_air_mouse_click_and_drag_are_told_apart():
    t = bench.evaluate(SEEDS, "new", desktop=True, scenarios=("quick_tap", "pinch_item", "lost_brief"))
    assert t.false == 0 and t.wrong <= 0.05 * t.runs, t.fails[:4]


def test_air_mouse_old_code_clicked_on_the_first_pinch_frame(tallies):
    old = bench.evaluate(SEEDS[:2], "old", desktop=True, scenarios=("fist_thumb", "wave", "resting"))
    assert old.false > 0


@pytest.fixture(scope="module")
def page():
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        pw = sync_api.sync_playwright().start()
    except Exception as e:
        pytest.skip(f"playwright unavailable: {e}")
    try:
        browser = pw.chromium.launch()
    except Exception as e:
        pw.stop()  # otherwise its event loop stays running and every later asyncio.run() fails
        pytest.skip(f"chromium unavailable: {e}")
        pytest.skip(f"chromium unavailable: {e}")
    pg = browser.new_page(viewport={"width": 1600, "height": 900})
    pg.goto(HUD.as_uri())
    pg.wait_for_function("window.VORTIS && window.VORTIS.closeMenu && window.VORTIS.menuState")
    pg.evaluate("window.__sent = []; window.VORTIS.onSend(m => window.__sent.push(m))")
    yield pg
    browser.close()
    pw.stop()


def _play(pg, run):
    pg.evaluate("window.__sent.length = 0")
    pg.evaluate("window.VORTIS.apply({pointer:{x:.5,y:.5,down:false,on:false}}); window.VORTIS.closeMenu()")
    for _t, ptr in bench.pointer_stream(run):
        pg.evaluate("p => window.VORTIS.apply({pointer:p})", ptr)
    return [m["item"] for m in pg.evaluate("window.__sent") if m.get("type") == "menu"]


@pytest.mark.parametrize("item", range(len(sim.MENU)))
@pytest.mark.parametrize("fps", (10, 30))
def test_real_hud_page_runs_the_item_the_hand_released_on(page, item, fps):
    run = sim.build("pinch_item", fps, SEEDS[0], item)
    assert _play(page, run) == [sim.MENU[item]]


@pytest.mark.parametrize("name", ("pinch_outside", "lost_long", "fist_during_pinch", "teleport", "other_hand", "wave", "resting"))
def test_real_hud_page_runs_nothing_when_the_pinch_is_cancelled_or_never_happened(page, name):
    for fps in (10, 30):
        for seed in SEEDS[:2]:
            assert _play(page, sim.build(name, fps, seed, 3)) == [], (name, fps, seed)

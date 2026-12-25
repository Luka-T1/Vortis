"""The real HUD page: how many frames one kind of change costs."""
from pathlib import Path

import pytest

HUD = Path(__file__).resolve().parent.parent / "gui" / "web_hud" / "hud.html"
COUNT = """async change => {
  const real = window.requestAnimationFrame; let n = 0;
  window.requestAnimationFrame = f => { n++; return real.call(window, f); };
  if (change) window.VORTIS.apply(change);
  await new Promise(r => setTimeout(r, 2500));
  window.requestAnimationFrame = real; return n; }"""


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
    pg = browser.new_page(viewport={"width": 1280, "height": 720})
    pg.goto(HUD.as_uri())
    pg.wait_for_function("!!(window.VORTIS && window.VORTIS.apply)")
    pg.evaluate("window.VORTIS.apply({status:'LISTENING', level:0, signal:1, log:[]})")
    pg.wait_for_timeout(4000)
    yield pg
    browser.close()
    pw.stop()


def test_a_changed_reading_costs_far_fewer_frames_than_a_new_status(page):
    reading = page.evaluate(COUNT, {"signal": 2})
    status = page.evaluate(COUNT, {"status": "THINKING"})
    page.evaluate("window.VORTIS.apply({status:'LISTENING'})")
    page.wait_for_timeout(2500)
    assert 1 <= reading < status / 3


def test_the_same_state_again_costs_no_more_than_rest(page):
    page.wait_for_timeout(1500)
    rest = max(page.evaluate(COUNT, None) for _ in range(3))        # hidden loops tick without drawing
    same = page.evaluate(COUNT, {"status": "LISTENING", "signal": 2, "log": []})
    reading = page.evaluate(COUNT, {"signal": 3})
    assert same <= rest + 2 < reading

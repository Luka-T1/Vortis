"""The wizard buttons in the real HUD page: a click in the panel reaches the host, a foreign frame does not."""
from pathlib import Path

import pytest

from core import lab
from core.formula.desk import Desk

HUD = Path(__file__).resolve().parent.parent / "gui" / "web_hud" / "hud.html"


@pytest.fixture(scope="module")
def page():
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        pw = sync_api.sync_playwright().start()
        browser = pw.chromium.launch()
    except Exception as e:
        pytest.skip(f"chromium unavailable: {e}")
    pg = browser.new_page(viewport={"width": 1600, "height": 900})
    pg.goto(HUD.as_uri())
    pg.wait_for_function("!!(window.VORTIS && window.VORTIS.apply)")
    pg.evaluate("window.__sent = []; window.VORTIS.onSend(m => window.__sent.push(m))")
    yield pg
    browser.close()
    pw.stop()


def _open(pg, desk):
    opened = lab.open_lab("formula", {}, desk.last)
    pg.evaluate("h => { window.__sent.length = 0; window.VORTIS.apply({doc:{title:'FORMULA',tag:'FORMULA',html:h}}); }", opened["html"])
    return opened["id"], pg.frame_locator("iframe").locator("#acts button")


def test_click_on_wizard_button_is_sent_once(page, tmp_path):
    desk = Desk(home=tmp_path)
    desk.command("pokreni wizard za opruge")
    sid, buttons = _open(page, desk)
    buttons.first.wait_for()
    assert buttons.all_text_contents() == [a["label"] for a in desk.last["actions"]]
    buttons.first.click()
    page.wait_for_function("window.__sent.some(m => m.type === 'formula')")
    sent = [m for m in page.evaluate("window.__sent") if m["type"] == "formula"]
    assert sent == [{"type": "formula", "id": sid, "say": "dalje"}]
    assert buttons.first.is_disabled()


def test_message_from_outside_the_panel_is_ignored(page):
    page.evaluate("window.__sent.length = 0; window.postMessage({vortis:'formula',id:'x',say:'dalje'},'*')")
    page.wait_for_timeout(150)
    assert not [m for m in page.evaluate("window.__sent") if m["type"] == "formula"]

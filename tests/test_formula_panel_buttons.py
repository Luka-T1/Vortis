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
    pg.wait_for_function("!!(window.VORTIS && window.VORTIS.apply)")
    pg.evaluate("window.__sent = []; window.VORTIS.onSend(m => window.__sent.push(m))")
    yield pg
    browser.close()
    pw.stop()


def _open(pg, desk):
    opened = lab.open_lab("formula", {}, desk.last)
    pg.evaluate("h => { window.__sent.length = 0; window.VORTIS.apply({doc:{id:h[0],title:'FORMULA',tag:'FORMULA',html:h[1]}}); }", [opened["id"], opened["html"]])
    pg.wait_for_function("id => { const f = document.querySelector('iframe'); if (!f || !f.srcdoc.includes(id) || !f.contentDocument) return false;"
                         " const b = f.contentDocument.querySelector('#acts button'); return !!b && !b.disabled; }", arg=opened["id"])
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


def _hand(pg, x, y, down):
    pg.evaluate("([x, y, d]) => window.VORTIS.apply({pointer: {on: true, x, y, down: d}})", [x, y, down])
    pg.wait_for_timeout(60)


def _aim(pg, button):
    box = button.bounding_box()
    return (box["x"] + box["width"] / 2) / 1600, (box["y"] + box["height"] / 2) / 900


def test_pinch_release_on_a_panel_button_clicks_it(page, tmp_path):
    desk = Desk(home=tmp_path)
    desk.command("pokreni wizard za opruge")
    sid, buttons = _open(page, desk)
    buttons.first.wait_for()
    x, y = _aim(page, buttons.first)
    _hand(page, x, y, False)
    _hand(page, x, y, True)
    assert not [m for m in page.evaluate("window.__sent") if m["type"] == "formula"]
    _hand(page, x, y, False)
    page.wait_for_function("window.__sent.some(m => m.type === 'formula')")
    sent = [m for m in page.evaluate("window.__sent") if m["type"] == "formula"]
    assert sent == [{"type": "formula", "id": sid, "say": "dalje"}]


def test_pinch_released_off_the_button_does_nothing(page, tmp_path):
    desk = Desk(home=tmp_path)
    desk.command("pokreni wizard za opruge")
    _, buttons = _open(page, desk)
    buttons.first.wait_for()
    x, y = _aim(page, buttons.first)
    _hand(page, x, y, False)
    _hand(page, x, y, True)
    _hand(page, x, y - 0.2, True)
    _hand(page, x, y - 0.2, False)
    page.wait_for_timeout(500)
    assert not [m for m in page.evaluate("window.__sent") if m["type"] == "formula"]


@pytest.mark.parametrize("up, view, axis, sign", [("y", "top", 1, 1), ("y", "front", 2, 1), ("y", "right", 0, 1), ("z", "top", 2, 1), ("z", "front", 1, -1)])
def test_hologram_view_faces_the_side_its_name_says(page, up, view, axis, sign):
    """The model axis that points at the viewer, worked out from the two rotations the page applies."""
    import math

    n = page.evaluate("([u, v]) => { const V = window.VORTIS; V.__n = (V.__n || 0) + 1;"
                      " V.apply({holo: {up: u}, holo_tool: {tool: 'view', view: v, n: V.__n + 9000}}); return [V.holo.HL.rx, V.holo.HL.ry]; }", [up, view])
    rx, ry = n
    toward = (-math.sin(ry) * math.cos(rx), math.sin(rx), math.cos(rx) * math.cos(ry))
    assert toward[axis] * sign == pytest.approx(1, abs=1e-9)

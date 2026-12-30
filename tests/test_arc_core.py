"""The Arc Core, panel glass and parallax: drawn on the real page, out of the way of everything else."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from memory import config_manager as cm

web_hud = pytest.importorskip("gui.web_hud")
HUD = Path(web_hud.__file__).parent / "web_hud" / "hud.html"
LOOK = {"motion": "full", "backdrop": "plain", "glow": True}
# How bright a ring of the core is, read from the canvas the core is drawn on.
RING = """() => {const c=document.getElementById('hud'),x=c.getContext('2d'),k=c.height/900;let n=0;
 const d=x.getImageData(Math.round(c.width/2-175*k),Math.round(265*k),Math.round(350*k),Math.round(350*k)).data;
 for(let i=0;i<d.length;i+=4)if(d[i+1]>150&&d[i+3]>150)n++;return n;}"""


@pytest.fixture(scope="module", params=["cpu", "gpu"])
def page(request):
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        pw = sync_api.sync_playwright().start()
    except Exception as e:
        pytest.skip(f"no playwright: {e}")
    try:
        browser = pw.chromium.launch()
    except Exception as e:
        pw.stop()
        pytest.skip(f"no browser: {e}")
    pg = browser.new_page(viewport={"width": 1600, "height": 900})
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.goto(HUD.as_uri() + "?gfx=" + request.param)
    yield pg
    browser.close()
    pw.stop()


def _show(page, **state):
    base = dict(status="SPEAKING", level=.5, views=[], card=None, doc=None, holo_desk=False,
                metrics={"cpu": 40, "mem": 90}, ui_look={**LOOK, "centre": "arc"})
    page.evaluate("s => window.VORTIS.apply(s)", {**base, **state})
    page.wait_for_timeout(450)
    return page.evaluate(RING)


def test_the_core_is_drawn_and_goes_away(page):
    assert _show(page) > 400
    assert _show(page, ui_look={**LOOK, "centre": "none"}) < 40
    assert not page.errors


@pytest.mark.parametrize("busy", [
    {"holo_desk": True}, {"views": ["models"]},
    {"card": {"title": "X", "rows": [["a", "b"]] * 6}},
])
def test_it_gives_way(page, busy):
    alone = _show(page)
    page.evaluate("window.VORTIS.apply({metrics:{cpu:1,mem:1}})")
    assert page.evaluate("s=>{window.VORTIS.apply(s);return 1}", busy)
    page.wait_for_timeout(450)
    assert page.evaluate(RING) < alone / 2 and not page.errors


def test_parallax_leans_and_comes_back(page):
    look = {**LOOK, "centre": "arc", "parallax": True}
    _show(page, ui_look=look)
    page.mouse.move(1500, 800)
    page.wait_for_timeout(700)
    leaning = page.evaluate("window.VORTIS.lookNow().lean")
    assert leaning[0] > .3 and leaning[1] > .2
    _show(page, ui_look={**look, "parallax": False})
    assert page.evaluate("window.VORTIS.lookNow().lean.join()") == "0,0" and not page.errors


def test_glass_changes_the_panels(page):
    seen = []
    for glass in ("solid", "normal", "clear", "nonsense"):
        _show(page, ui_look={**LOOK, "glass": glass})
        seen.append(page.evaluate("window.VORTIS.lookNow().fill"))
    assert len(set(seen[:3])) == 3 and seen[3] == seen[1]


def test_readings_are_sent_only_for_the_core(monkeypatch):
    sent, look = [], {"centre": "none"}
    monkeypatch.setattr(web_hud, "STATE", NS(get=lambda k: look, update=lambda **k: sent.append(k)))
    feeder = NS(_readings_t=0.0)
    web_hud.Feeder.readings(feeder)
    assert sent == []
    look["centre"] = "arc"
    web_hud.Feeder.readings(feeder)
    web_hud.Feeder.readings(feeder)
    assert len(sent) == 1 and set(sent[0]["metrics"]) == {"cpu", "mem"}


def test_choices_are_checked():
    out = cm.sanitize_ui_look({"centre": "arc", "glass": "clear", "parallax": True})
    assert (out["centre"], out["glass"], out["parallax"]) == ("arc", "clear", True)
    out = cm.sanitize_ui_look({"centre": "sun", "glass": 3, "parallax": "yes"})
    assert (out["centre"], out["glass"], out["parallax"]) == ("none", "normal", False)

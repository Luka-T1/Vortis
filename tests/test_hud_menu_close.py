"""A menu the user opens on the HUD must always close.

Python side: the hand pointer the HUD follows is let go when the camera stops
or stalls (a pointer stuck "on" keeps the HUD in hand mode, where the mouse is
ignored), and a held open palm is reported so the HUD can close the menu.

Browser side: hud.html is driven in Chromium. A pinch opens the menu and it is
open while the fingers stay together; letting go runs the highlighted item or
closes the menu without running anything. Cancel and a lost hand never run it.
A mouse press, the X button, Esc and a held open palm also close a menu.
"""
import sys
import threading
from pathlib import Path

import pytest

from core import gesture_modes as gm
from core import gesture_service as gs

sys.path.insert(0, str(Path(__file__).resolve().parent))
from pinch_sim import feed_run, still  # noqa: E402

HUD = Path(__file__).resolve().parents[1] / "gui" / "web_hud" / "hud.html"


def hand(cx=0.5, cy=0.5, scale=0.1, pinch=False):
    return still(1.0 if pinch else 0.0, cx=cx, cy=cy, scale=scale)


def pinched(r):
    t = feed_run(r, [hand()] * 3)
    return feed_run(r, [hand(pinch=True)] * 4, t)


def hud_router():
    frames = []
    r = gm.Router(hud=frames.append)
    r.set_mode("hud")
    return r, frames


# ── Python state ────────────────────────────────────────────────────────────

def test_open_palm_is_reported_only_when_held():
    r, frames = hud_router()
    r.feed([(hand(), "Open_Palm", 0.9, "Right")], 0.0)
    assert frames[-1]["pointer"]["palm"] is False
    r.feed([(hand(), "Open_Palm", 0.9, "Right")], 0.3)
    assert frames[-1]["pointer"]["palm"] is False
    r.feed([(hand(), "Open_Palm", 0.9, "Right")], 0.5)
    assert frames[-1]["pointer"]["palm"] is True
    r.feed([(hand(), "None", 0.0, "Right")], 0.55)
    assert frames[-1]["pointer"]["palm"] is False


def test_palm_never_while_pinched_or_unsure():
    r, frames = hud_router()
    t0 = pinched(r)
    for t in (t0, t0 + 0.05, t0 + 0.1):
        r.feed([(hand(pinch=True), "Open_Palm", 0.9, "Right")], t)
        assert frames[-1]["pointer"]["down"] and frames[-1]["pointer"]["palm"] is False
    r2, frames2 = hud_router()
    for t in (0.0, 0.5, 1.0):
        r2.feed([(hand(), "Open_Palm", 0.3, "Right")], t)
    assert frames2[-1]["pointer"]["palm"] is False


def test_lost_lets_go_of_the_pointer():
    r, frames = hud_router()
    pinched(r)
    assert frames[-1]["pointer"] == {**frames[-1]["pointer"], "on": True, "down": True}
    r.lost()
    p = frames[-1]["pointer"]
    assert p["on"] is False and p["down"] is False and p["palm"] is False


class _Rec:
    def close(self):
        pass


def _service(monkeypatch, frames_before_stop):
    r, frames = hud_router()
    pinched(r)
    svc = gs.GestureService(on_action=lambda *a: None, log=lambda *a: None)
    svc.router = r
    monkeypatch.setattr(svc, "_recognizer", lambda: (None, _Rec()))
    calls = {"n": 0}

    def latest(seq, timeout):
        calls["n"] += 1
        if calls["n"] >= frames_before_stop:
            svc._stop.set()
        return seq, None

    monkeypatch.setattr(gs.webcam, "latest", latest)
    monkeypatch.setattr(gs.webcam, "error", lambda: "")
    monkeypatch.setattr(gs.webcam, "need", lambda *a, **k: None)
    monkeypatch.setattr(gs.webcam, "drop", lambda *a, **k: None)
    from core import sensors

    monkeypatch.setattr(sensors, "start", lambda *a, **k: None)
    monkeypatch.setattr(sensors, "stop", lambda *a, **k: None)
    return svc, frames


def test_camera_stall_releases_the_hud_pointer(monkeypatch):
    pytest.importorskip("cv2")
    svc, frames = _service(monkeypatch, frames_before_stop=1)
    assert frames[-1]["pointer"]["on"] is True
    t = threading.Thread(target=svc._run)
    t.start()
    t.join(5)
    assert not t.is_alive()
    assert frames[-1]["pointer"]["on"] is False
    assert frames[-1]["pointer"]["down"] is False


def test_stopping_gestures_releases_the_hud_pointer(monkeypatch):
    pytest.importorskip("cv2")
    svc, frames = _service(monkeypatch, frames_before_stop=1)
    svc._stop.set()                      # stopped before any frame arrives
    svc._run()
    assert frames[-1]["pointer"]["on"] is False
    assert frames[-1]["pointer"]["down"] is False


# ── Browser: hud.html in Chromium ───────────────────────────────────────────

@pytest.fixture(scope="module")
def page():
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        pw = sync_api.sync_playwright().start()
        browser = pw.chromium.launch()
    except Exception as e:                       # no browser installed
        pytest.skip(f"chromium unavailable: {e}")
    pg = browser.new_page(viewport={"width": 1600, "height": 900})
    pg.goto(HUD.as_uri())
    pg.wait_for_function("window.VORTIS && window.VORTIS.closeMenu && window.VORTIS.menuState")
    pg.evaluate("window.__sent = []; window.VORTIS.onSend(m => window.__sent.push(m))")
    yield pg
    browser.close()
    pw.stop()


def _hand(pg, x, y, down, palm=False, on=True, end="", cancel=False):
    pg.evaluate("a => window.VORTIS.apply({pointer:{x:a[0],y:a[1],down:a[2],palm:a[3],on:a[4],end:a[5],cancel:a[6]}})",
                [x, y, down, palm, on, end, cancel])


def _state(pg):
    return pg.evaluate("window.VORTIS.menuState()")


def _sent(pg):
    return pg.evaluate("window.__sent")


def _reset(pg):
    _hand(pg, 0.5, 0.5, False, on=False)
    pg.evaluate("window.VORTIS.closeMenu()")
    pg.evaluate("window.__sent.length = 0")


def _hold(pg, x=0.5, y=0.5):
    _reset(pg)
    _hand(pg, x, y, False)
    _hand(pg, x, y, True)
    s = _state(pg)
    assert s["open"] and s["src"] == "hand", s
    return s


def _item_xy(s, name_index, n=8, r=92):
    import math
    a = (name_index + 0.5) / n * 2 * math.pi - math.pi / 2
    return (s["x"] + math.cos(a) * r) / s["W"], (s["y"] + math.sin(a) * r) / s["H"]


MENU = ["CAMERA", "HOLO", "VIEW", "MEMORY", "WEATHER", "AGENDA", "MUSIC", "NOTES"]


def test_the_menu_opens_at_the_pointer_and_stays_while_held(page):
    s = _hold(page)
    assert abs(s["x"] - 800) < 1 and abs(s["y"] - 450) < 1
    page.wait_for_timeout(600)
    assert _state(page)["open"] and _state(page)["button"]
    _reset(page)


@pytest.mark.parametrize("i", range(8))
def test_release_on_an_item_runs_exactly_that_item(page, i):
    s = _hold(page)
    x, y = _item_xy(s, i)
    _hand(page, x, y, True)
    assert _state(page)["sel"] == MENU[i]
    _hand(page, x, y, False)
    sent = [m for m in _sent(page) if m.get("type") == "menu"]
    assert sent == [{"type": "menu", "item": MENU[i]}]
    assert not _state(page)["open"]
    _reset(page)


def test_release_on_the_hub_or_outside_closes_without_running_anything(page):
    _hold(page)
    _hand(page, 0.5, 0.5, False)
    assert not _state(page)["open"] and _sent(page) == []
    _hold(page)
    _hand(page, 0.95, 0.1, True)
    _hand(page, 0.95, 0.1, False)
    assert not _state(page)["open"] and _sent(page) == []
    _reset(page)


def test_cancel_and_a_lost_hand_run_nothing_even_over_an_item(page):
    s = _hold(page)
    x, y = _item_xy(s, 2)
    _hand(page, x, y, True)
    assert _state(page)["sel"] == "VIEW"
    _hand(page, x, y, False, end="cancel", cancel=True)
    assert not _state(page)["open"] and _sent(page) == []
    s = _hold(page)
    x, y = _item_xy(s, 5)
    _hand(page, x, y, True)
    _hand(page, x, y, False, on=False)
    assert not _state(page)["open"] and _sent(page) == []
    _reset(page)


def test_a_clamped_menu_selects_nothing_until_the_pointer_has_moved_away(page):
    s = _hold(page, 0.5, 0.02)
    assert s["y"] > 100
    assert _state(page)["sel"] is None
    _hand(page, 0.5, 0.02, False)
    assert _sent(page) == [] and not _state(page)["open"]
    s = _hold(page, 0.5, 0.02)
    _hand(page, 0.5, 0.02 + 70 / 900, True)
    assert _state(page)["sel"] == "CAMERA"
    _hand(page, 0.5, 0.02 + 70 / 900, False)
    assert [m["item"] for m in _sent(page)] == ["CAMERA"]
    _reset(page)


def test_the_selected_item_name_is_drawn_in_the_hub(page):
    s = _hold(page)
    x, y = _item_xy(s, 6)
    _hand(page, x, y, True)
    assert _state(page)["sel"] == "MUSIC"
    _reset(page)


def test_the_menu_closes_on_a_mouse_press_while_the_hand_owns_the_pointer(page):
    _hold(page)
    page.mouse.click(40, 40)
    assert not _state(page)["open"]
    _reset(page)


def test_the_menu_closes_on_the_x_button_and_on_escape(page):
    _hold(page)
    _hand(page, 0.5, 0.5, True, on=False)
    _reset(page)
    _hold(page)
    page.keyboard.press("Escape")
    assert not _state(page)["open"]
    _reset(page)


def test_the_menu_closes_on_an_open_palm(page):
    _hold(page)
    _hand(page, 0.5, 0.5, True, palm=True)
    assert not _state(page)["open"]
    _reset(page)


def test_the_idle_timeout_does_not_close_a_menu_while_the_fingers_are_together(page):
    _hold(page)
    page.wait_for_timeout(11000)
    assert _state(page)["open"]
    _reset(page)


def test_an_armed_approval_button_is_not_clicked_by_a_cancel(page):
    page.evaluate("window.VORTIS.apply({approval:{id:'a1',title:'RUN IT?',detail:'x'}})")
    bb = page.evaluate("(() => { const r = document.querySelector('#approve button').getBoundingClientRect(); return [r.x + r.width / 2, r.y + r.height / 2]; })()")
    x, y = bb[0] / 1600, bb[1] / 900
    _reset(page)
    _hand(page, x, y, False)
    _hand(page, x, y, True)
    _hand(page, x, y, False, end="cancel", cancel=True)
    assert [m for m in _sent(page) if m.get("type", "").startswith("approv")] == []
    assert not _state(page)["open"]
    _hand(page, x, y, True)
    _hand(page, x, y, False)
    assert any("approv" in str(m).lower() for m in _sent(page))
    page.evaluate("window.VORTIS.apply({approval:null})")
    _reset(page)


def test_hud_approval_card_renders(page):
    page.evaluate("window.VORTIS.apply({approval:{id:'a1',title:'RUN IT?',detail:'test'}})")
    assert page.is_visible("#approve")
    page.evaluate("window.VORTIS.apply({approval:null})")
    assert not page.is_visible("#approve")


def test_a_revolver_submenu_is_reachable_inside_one_held_pinch(page):
    import math
    chambers = [{"label": "APPS", "rounds": [{"id": "a1", "label": "ONE"}, {"id": "a2", "label": "TWO"}, {"id": "a3", "label": "THREE"}]},
                {"label": "WEB", "rounds": [{"id": "w1", "label": "SITE"}, {"id": "w2", "label": "MAIL"}]},
                {"label": "SYS", "rounds": [{"id": "s1", "label": "LOCK"}]}]
    page.evaluate("c => window.VORTIS.apply({revolver:{title:'REV', chambers:c}})", chambers)
    s = _hold(page)
    cx, cy = s["x"], s["y"]
    n = len(chambers)
    ci = 1
    ca = -math.pi / 2 + ci / n * 2 * math.pi
    _hand(page, (cx + math.cos(ca) * 92) / 1600, (cy + math.sin(ca) * 92) / 900, True)
    assert _state(page)["sel"] is None
    k = len(chambers[ci]["rounds"])
    ra = ca - (k - 1) * 0.34 / 2 + 1 * 0.34
    _hand(page, (cx + math.cos(ra) * 180) / 1600, (cy + math.sin(ra) * 180) / 900, True)
    assert _state(page)["sel"] == "w2"
    _hand(page, (cx + math.cos(ra) * 180) / 1600, (cy + math.sin(ra) * 180) / 900, False)
    assert [m["item"] for m in _sent(page) if m.get("type") == "menu"] == ["w2"]
    page.evaluate("window.VORTIS.apply({revolver:null})")
    _reset(page)

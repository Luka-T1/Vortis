"""A menu the user opens on the HUD must always close.

Python side: the hand pointer the HUD follows is let go when the camera stops
or stalls (a pointer stuck "on" keeps the HUD in hand mode, where the mouse is
ignored), and a held open palm is reported so the HUD can close the menu.

Browser side: hud.html is driven in Chromium. A menu opened by a pinch closes
by a second pinch, a mouse press (also while the hand owns the pointer), the X
button, Esc, a held open palm and the idle timeout.
"""
import threading
from pathlib import Path

import pytest

from core import gesture_modes as gm
from core import gesture_service as gs

HUD = Path(__file__).resolve().parents[1] / "gui" / "web_hud" / "hud.html"


def hand(cx=0.5, cy=0.5, scale=0.1, pinch=False):
    pts = [(cx, cy + scale, 0.0)] * 21
    pts = list(pts)
    for i in (5, 9, 13, 17):
        pts[i] = (cx, cy - scale, 0.0)
    pts[4] = (cx + 0.3 * scale, cy - scale, 0.0)
    pts[8] = (cx + (0.32 if pinch else 1.5) * scale, cy - scale, 0.0)
    return pts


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
    for t in (0.0, 0.5, 1.0):
        r.feed([(hand(pinch=True), "Open_Palm", 0.9, "Right")], t)
        assert frames[-1]["pointer"]["palm"] is False
    r2, frames2 = hud_router()
    for t in (0.0, 0.5, 1.0):
        r2.feed([(hand(), "Open_Palm", 0.3, "Right")], t)
    assert frames2[-1]["pointer"]["palm"] is False


def test_lost_lets_go_of_the_pointer():
    r, frames = hud_router()
    r.feed([(hand(pinch=True), "None", 0.0, "Right")], 0.0)
    assert frames[-1]["pointer"] == {**frames[-1]["pointer"], "on": True, "down": True}
    r.lost()
    p = frames[-1]["pointer"]
    assert p["on"] is False and p["down"] is False and p["palm"] is False


class _Rec:
    def close(self):
        pass


def _service(monkeypatch, frames_before_stop):
    r, frames = hud_router()
    r.feed([(hand(pinch=True), "None", 0.0, "Right")], 0.0)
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
    yield pg
    browser.close()
    pw.stop()


def _hand(pg, x, y, down, palm=False, on=True):
    pg.evaluate("a => window.VORTIS.apply({pointer:{x:a[0],y:a[1],down:a[2],palm:a[3],on:a[4]}})",
                [x, y, down, palm, on])


def _state(pg):
    return pg.evaluate("window.VORTIS.menuState()")


def _open_by_pinch(pg, x=0.5, y=0.5):
    _hand(pg, x, y, False)
    pg.evaluate("window.VORTIS.closeMenu()")
    _hand(pg, x, y, True)
    _hand(pg, x, y, False)
    s = _state(pg)
    assert s["open"] and s["src"] == "hand", s
    return s


def _reset(pg):
    _hand(pg, 0.5, 0.5, False, on=False)
    pg.evaluate("window.VORTIS.closeMenu()")


def test_hud_menu_stays_open_after_the_opening_pinch(page):
    _open_by_pinch(page)
    page.wait_for_timeout(600)
    assert _state(page)["open"]
    assert _state(page)["button"]
    _reset(page)


def test_hud_menu_closes_on_second_pinch_off_the_items(page):
    _open_by_pinch(page)
    _hand(page, 0.5, 0.5, True)          # second pinch on the hub, not an item
    _hand(page, 0.5, 0.5, False)
    assert not _state(page)["open"]
    _open_by_pinch(page)
    _hand(page, 0.95, 0.1, False)        # far outside the ring
    _hand(page, 0.95, 0.1, True)
    _hand(page, 0.95, 0.1, False)
    assert not _state(page)["open"]
    _reset(page)


def test_hud_menu_closes_on_mouse_press_while_the_hand_owns_the_pointer(page):
    _open_by_pinch(page)
    page.mouse.click(40, 40)
    assert not _state(page)["open"]
    _reset(page)


def test_hud_menu_closes_on_mouse_click_outside(page):
    _open_by_pinch(page)
    _hand(page, 0.5, 0.5, False, on=False)  # hand leaves: the mouse drives again
    assert _state(page)["src"] == "mouse" and _state(page)["open"]
    page.mouse.click(40, 860)
    assert not _state(page)["open"]
    _reset(page)


def test_hud_menu_closes_on_x_button(page):
    _open_by_pinch(page)
    _hand(page, 0.5, 0.5, False, on=False)
    page.click("#menuClose")
    assert not _state(page)["open"]
    assert not page.is_visible("#menuClose")
    _reset(page)


def test_hud_menu_closes_on_escape(page):
    _open_by_pinch(page)
    page.keyboard.press("Escape")
    assert not _state(page)["open"]
    _reset(page)


def test_hud_menu_closes_on_open_palm(page):
    _open_by_pinch(page)
    _hand(page, 0.5, 0.5, False, palm=True)
    assert not _state(page)["open"]
    _reset(page)


def test_hud_menu_closes_on_idle_timeout(page):
    _open_by_pinch(page)
    page.wait_for_timeout(11000)
    assert not _state(page)["open"]
    _reset(page)


def test_hud_menu_item_is_still_picked_by_pinch(page):
    s = _open_by_pinch(page)
    # the first sector of the plain radial sits straight above the hub
    x, y = s["x"] / s["W"], (s["y"] - 92) / s["H"]
    _hand(page, x, y, False)
    _hand(page, x, y, True)
    _hand(page, x, y, False)
    s = _state(page)
    assert not s["open"] and s["picked"] == "CAMERA"
    _reset(page)


def test_hud_approval_card_renders(page):
    # The approval card's script used to sit outside the HUD's scope and failed
    # on load, which also kept every later wrapper (the menu guard) from running.
    page.evaluate("window.VORTIS.apply({approval:{id:'a1',title:'RUN IT?',detail:'test'}})")
    assert page.is_visible("#approve")
    page.evaluate("window.VORTIS.apply({approval:null})")
    assert not page.is_visible("#approve")

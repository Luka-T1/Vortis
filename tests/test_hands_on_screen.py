"""What hands and voice do to the things on the Vortis screen: move, size, turn,
scroll, show again - and that two pinched hands never touch the window itself."""
import sys
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import pinch_sim
from core import gesture_modes as gm
from core import gesture_service as gs
from core import gestures, hud_views
from core.hud_state import STATE

HUD = Path(__file__).resolve().parents[1] / "gui" / "web_hud" / "hud.html"
WIDE = 16 / 9


@pytest.fixture(autouse=True)
def clean():
    def wipe():
        STATE.update(views=[], doc=None, card=None, holo=None, clay=None, hud_move=None, scroll=None, two_hands=None)
    wipe()
    yield
    wipe()


def camera_hand(cx, cy, pinch=0.0):
    pts = pinch_sim.project(pinch_sim.pose(pinch_sim.Person(), pinch), pinch_sim.Person(), (0, 0), 0.2)
    return [NS(x=1 - (cx + x / WIDE), y=cy + y, z=z) for x, y, z in pts]


def two_fingers(cy):
    pts = pinch_sim.pose(pinch_sim.Person(), 0.0).copy()
    for i, j in ((14, 14), (15, 15), (16, 16), (18, 18), (19, 19), (20, 20), (4, 4)):
        pts[i] = pinch_sim.FIST[j]
    pts[8, 0], pts[12, 0] = -0.12, 0.02
    pts = pinch_sim.project(pts, pinch_sim.Person(), (0, 0), 0.2)
    return [NS(x=1 - (0.5 + x / WIDE), y=cy + y, z=z) for x, y, z in pts]


class Stage:
    """The gesture service fed with camera hands, on a clock of its own."""

    def __init__(self, monkeypatch, mode="hud"):
        self.actions, self.two, self.scrolled, self.model = [], [], [], []
        self.t = 100.0
        monkeypatch.setattr(gm, "time", NS(monotonic=lambda: self.t))
        self.router = gm.Router(mode=mode, sticky=True, aspect=WIDE, two=self.two.append,
                                text_scroll=self.scrolled.append, shape=lambda s: None,
                                inventor=lambda *a: self.model.append(a), bindings=gm.load_mode_bindings("/nowhere"))
        self.service = gs.GestureService(lambda a, g: self.actions.append(a), log=lambda m: None)
        self.service.router = self.router
        self.service.bindings = dict(gestures.DEFAULT_BINDINGS)
        self.interpreter = gestures.Interpreter()

    def play(self, hands_at, seconds=1.6, label="None"):
        n = int(seconds * 20)
        for i in range(n):
            hands = hands_at(i / (n - 1))
            self.t += 0.05
            self.service._handle(self.interpreter, NS(
                hand_landmarks=hands, gestures=[[NS(category_name=label, score=0.9)] for _ in hands],
                handedness=[[NS(category_name=s, score=0.95)] for s in ("Left", "Right")[:len(hands)]]),
                int(self.t * 1000))


def apart(pinch):
    return lambda u: [camera_hand(0.42 - 0.2 * u, 0.45, pinch), camera_hand(0.58 + 0.2 * u, 0.45, pinch)]


def test_two_pinched_hands_size_the_thing_and_not_the_window(monkeypatch):
    s = Stage(monkeypatch)
    s.play(apart(1.0))
    assert s.actions == []
    first, last = s.two[0], s.two[-1]
    assert last[2] - last[0] > first[2] - first[0] + 0.3
    s.play(lambda u: [], 0.5)
    assert s.two[-1] is None


def test_two_open_hands_still_make_the_window_full_screen(monkeypatch):
    s = Stage(monkeypatch)
    s.play(apart(0.0))
    assert s.actions == ["window_big"] and s.two == []


def test_two_fingers_scroll_the_document_and_do_not_toggle_the_air_mouse(monkeypatch):
    s = Stage(monkeypatch)
    s.play(lambda u: [two_fingers(0.7 - 0.2 * u)], label="Victory")
    assert sum(s.scrolled) == pytest.approx(0.2 * gm.SCROLL_GAIN, abs=0.05)
    assert s.actions == [] and not s.router.air_mouse


def test_a_real_v_sign_still_toggles_the_air_mouse(monkeypatch):
    s = Stage(monkeypatch)
    s.play(lambda u: [camera_hand(0.5, 0.6)], label="Victory")
    assert s.actions == ["toggle_pointer"] and s.router.air_mouse


def test_two_hands_in_inventor_slide_together_and_zoom_apart(monkeypatch):
    s = Stage(monkeypatch, "inventor")
    s.play(lambda u: [camera_hand(0.3 + 0.2 * u, 0.6), camera_hand(0.6 + 0.2 * u, 0.6)])
    assert s.model and {o[0] for o in s.model} == {"pan"}
    assert sum(o[1] for o in s.model) == pytest.approx(0.2, abs=0.02)
    s.model.clear()
    s.play(apart(0.0))
    assert s.model and {o[0] for o in s.model[2:]} == {"zoom"}


@pytest.mark.parametrize("front, desk, mode", [("inventor", True, "hud"), ("inventor", False, "inventor"),
                                               ("desktop", True, "desktop")])
def test_the_open_desk_keeps_the_hands_while_inventor_is_in_front(monkeypatch, front, desk, mode):
    both = lambda hands, now: None
    both.is_open = lambda: desk
    monkeypatch.setattr(gm, "foreground_mode", lambda: front)
    r = gm.Router(both=both)
    r.feed([], 10.0)
    assert r.mode == mode


def test_by_voice_it_acts_on_the_thing_on_top():
    from plugins import hud_panels

    assert "Nothing" in hud_panels.run({"action": "move", "where": "left"})
    STATE.update(doc={"id": 1, "title": "Brief"})
    assert "document" in hud_panels.run({"action": "move", "where": "left"})
    assert STATE.get("hud_move")["op"] == "move" and STATE.get("hud_move")["on"] == "doc"
    assert "Say where" in hud_panels.run({"action": "scroll", "where": "left"})
    assert "Only a 3D part" in hud_panels.run({"action": "turn", "where": "left"})
    STATE.update(holo={"open": True})
    hud_panels.run({"action": "turn", "where": "left"})
    assert STATE.get("hud_move")["on"] == "holo"
    hud_panels.run({"action": "bigger", "panel": "document"})
    assert STATE.get("hud_move")["on"] == "doc"
    STATE.update(clay={"open": True})
    assert "clay tool" in hud_panels.run({"action": "bigger"})


def test_full_screen_by_voice_reaches_the_window():
    from plugins import hud_panels

    done = []
    hud_panels.run({"action": "fullscreen"}, NS(gesture_action=done.append))
    hud_panels.run({"action": "window"}, NS(gesture_action=done.append))
    assert done == ["window_big", "window_small"]


def test_a_windows_scroll_goes_to_the_document_only_when_vortis_is_in_front(monkeypatch):
    STATE.update(doc={"id": 1, "title": "Brief"})
    monkeypatch.setattr(gm, "foreground_mode", lambda: "desktop")
    assert hud_views.instead_of("computer_settings", {"action": "scroll_down"}, "scroll down", 0.0) == ""
    monkeypatch.setattr(gm, "foreground_mode", lambda: "hud")
    assert "scroll down" in hud_views.instead_of("computer_settings", {"action": "scroll_down"}, "scroll down", 0.0)
    assert hud_views.instead_of("computer_settings", {"action": "volume_up"}, "louder", 0.0) == ""
    STATE.update(doc=None)
    assert hud_views.instead_of("computer_settings", {"action": "scroll_down"}, "scroll down", 0.0) == ""


def test_show_it_again(monkeypatch):
    from gui import web_hud

    monkeypatch.setitem(web_hud._LAST, "doc", {"id": 7, "title": "Brief", "text": "x"})
    assert "Brief" in hud_views.show_again() and STATE.get("doc")["id"] == 7


@pytest.fixture(scope="module")
def page():
    sync_api = pytest.importorskip("playwright.sync_api")
    try:
        pw = sync_api.sync_playwright().start()
        browser = pw.chromium.launch()
    except Exception as e:
        pytest.skip(f"no browser: {e}")
    pg = browser.new_page(viewport={"width": 1600, "height": 900})
    pg.errors = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.goto(HUD.as_uri())
    yield pg
    browser.close()
    pw.stop()


class Doc:
    n = 0

    def __init__(self, page):
        self.page = page
        Doc.n += 10
        self.apply(doc={"id": Doc.n, "title": "Brief", "text": "\n\n".join(f"line {i}" for i in range(200))})
        page.wait_for_function("document.getElementById('doc').classList.contains('on')")
        self.voice("move", "center")

    def apply(self, **s):
        self.page.evaluate("s => window.VORTIS.apply(s)", s)

    def voice(self, op, where=""):
        Doc.n += 1
        self.apply(hud_move={"n": Doc.n, "id": "t", "on": "doc", "op": op, "where": where})

    def box(self):
        return self.page.evaluate("(()=>{const d=document.getElementById('doc');"
                                  "return [d.offsetLeft,d.offsetTop,d.offsetWidth,d.offsetHeight]})()")

    def top(self):
        return self.page.evaluate("document.getElementById('docBody').scrollTop")


def test_the_page_moves_sizes_and_scrolls_the_document(page):
    d = Doc(page)
    x, y, w, h = d.box()
    d.voice("move", "left")
    assert d.box()[0] == 20
    d.voice("move", "right")
    assert d.box()[0] + w == pytest.approx(1580, abs=2)
    d.voice("move", "center")
    d.voice("bigger")
    assert d.box()[2] == pytest.approx(w * 1.25, abs=2)
    d.voice("normal")
    assert d.box()[2:] == [w, h]
    d.voice("scroll", "down")
    page.wait_for_function("document.getElementById('docBody').scrollTop > 200")
    d.voice("scroll", "top")
    page.wait_for_function("document.getElementById('docBody').scrollTop === 0")
    d.apply(scroll={"id": "h1", "dy": 0.5, "hand": True})
    assert d.top() > 100
    assert page.errors == []


def test_two_hands_size_the_document_on_the_page(page):
    d = Doc(page)
    w = d.box()[2]
    d.apply(two_hands=[0.4, 0.5, 0.6, 0.5])
    d.apply(two_hands=[0.35, 0.5, 0.65, 0.5])
    assert d.box()[2] == pytest.approx(w * 1.5, abs=3)
    d.apply(two_hands=None)
    d.apply(two_hands=[0.35, 0.5, 0.65, 0.5])
    assert d.box()[2] == pytest.approx(w * 1.5, abs=3)
    d.apply(two_hands=None)
    Doc(page)
    assert d.box()[2] == w and page.errors == []


def test_two_hands_and_voice_bring_the_part_closer(page):
    page.evaluate("window.VORTIS.apply({doc:null,holo:{open:true}})")
    dist = "window.VORTIS.holo.HL.dist"
    page.evaluate(f"{dist}=200")
    page.evaluate("window.VORTIS.apply({two_hands:[.4,.5,.6,.5]});window.VORTIS.apply({two_hands:[.35,.5,.65,.5]})")
    assert page.evaluate(dist) == pytest.approx(200 / 1.5, abs=1)
    page.evaluate("window.VORTIS.apply({two_hands:null,hud_move:{n:99999,id:'t',on:'holo',op:'smaller',where:''}})")
    assert page.evaluate(dist) > 150
    ry = page.evaluate("window.VORTIS.holo.HL.ry")
    page.evaluate("window.VORTIS.apply({hud_move:{n:99998,id:'t',on:'holo',op:'turn',where:'right'}})")
    assert page.evaluate("window.VORTIS.holo.HL.ry") > ry + 0.7
    page.evaluate("window.VORTIS.apply({holo:{open:false}})")
    assert page.errors == []


def test_the_inventor_picture_moves_by_voice(monkeypatch):
    from core.inventor import ops, service

    seen = []
    s = service.InventorService.__new__(service.InventorService)
    s.worker = NS(call=lambda job, **k: job("app"))
    monkeypatch.setattr(ops, "move_camera", lambda app, orbit, pan, zoom: seen.append((orbit, pan, zoom)))
    for where in s.LOOKS:
        assert s.look(where).startswith("Done")
    assert len(set(seen)) == 10 and "Say how" in s.look("sideways")

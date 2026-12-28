"""The modelling desk as the hand meets it: hud.html in Chromium, wired to the real desk."""
import json
from pathlib import Path

import pytest

from core import clay
from core.hud_state import STATE

HUD = Path(__file__).resolve().parents[1] / "gui" / "web_hud" / "hud.html"
THREE = HUD.parent / "vendor" / "three.min.js"
# These tests check geometry, not pixels, and drawing WebGL without a GPU can stall
# a CI machine for minutes. Everything of three.js is real except the drawing.
NO_DRAWING = """
;THREE.WebGLRenderer=function(o){const cv=o.canvas;let ratio=1;
 this.setClearColor=()=>{};this.setPixelRatio=r=>{ratio=r;};
 this.setSize=(w,h)=>{cv.width=Math.floor(w*ratio);cv.height=Math.floor(h*ratio);};
 this.render=(scene,cam)=>{scene.updateMatrixWorld();cam.updateMatrixWorld();};};
"""


@pytest.fixture(scope="module")
def browser_page():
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
    pg.route("**/vendor/three.min.js*", lambda r: r.fulfill(
        body=THREE.read_text(encoding="utf-8") + NO_DRAWING, content_type="application/javascript"))
    pg.goto(HUD.as_uri())
    pg.evaluate("window.__sent=[];window.VORTIS.onSend(m=>window.__sent.push(m))")
    yield pg
    browser.close()
    pw.stop()


class Rig:
    def __init__(self, page, desk):
        self.page, self.desk = page, desk
        self.apply(pointer=None, clay_two=None)

    def apply(self, **state):
        self.page.evaluate("s => window.VORTIS.apply(s)", state)

    def sync(self):
        """What the bridge does: actions to the desk, the new state back."""
        for m in self.page.evaluate("window.__sent.splice(0)"):
            if m.get("type") == "clay":
                self.desk.touch(json.loads(json.dumps(m)))
        self.apply(clay=STATE.get("clay"))

    def hand(self, x, y, down, end="release", cancel=False):
        self.apply(pointer={"x": x, "y": y, "down": down, "on": True, "end": end, "cancel": cancel})
        self.page.wait_for_timeout(50)

    def at(self, *mm):
        return self.page.evaluate("p => window.VORTIS.clay.screen(...p)", list(mm))

    def drag(self, start, end, steps=5, let_go=True):
        self.hand(*start, False)
        self.hand(*start, True)
        for i in range(1, steps + 1):
            self.hand(*(a + (b - a) * i / steps for a, b in zip(start, end)), True)
        if let_go:
            self.hand(*end, False)
            self.sync()

    def press(self, selector):
        x, y = self.page.evaluate("s=>{const r=document.querySelector(s).getBoundingClientRect();"
                                  "return [(r.x+r.width/2)/1600,(r.y+r.height/2)/900]}", selector)
        self.hand(x, y, False)
        self.hand(x, y, True)
        self.hand(x, y, False)
        self.sync()

    def two(self, *v):
        self.apply(pointer=None, clay_two=list(v) if v else None)
        self.page.wait_for_timeout(50)


@pytest.fixture()
def rig(browser_page, tmp_path, monkeypatch):
    d = clay.Desk(tmp_path / "clay.json")
    d.v = 1000 * (1 + getattr(rig, "n", 0))
    rig.n = getattr(rig, "n", 0) + 1
    monkeypatch.setattr(clay, "_DESK", d)
    d.show()
    d.add("box")
    r = Rig(browser_page, d)
    r.sync()
    browser_page.wait_for_function("window.VORTIS.clay.C.ready")
    browser_page.wait_for_timeout(80)
    r.press("#clay [data-view]")
    yield r
    d.hide()
    r.sync()
    assert browser_page.errors == []


def test_pulling_the_top_makes_the_cube_taller_and_keeps_its_foot(rig):
    rig.drag(rig.at(0, 0, 40), rig.at(0, 0, 60))
    p = rig.desk.parts[0]
    assert p["size"][:2] == [40, 40] and 57 <= p["size"][2] <= 63
    assert p["pos"][2] == pytest.approx(p["size"][2] / 2)
    assert p["size"][2] == round(p["size"][2])


def test_pushing_a_side_face_in_moves_only_that_face(rig):
    # The camera looks from -y, so the front face is the one at y = -20.
    rig.drag(rig.at(0, -20, 20), rig.at(0, -8, 20))
    p = rig.desk.parts[0]
    assert p["size"][0] == 40 and 24 <= p["size"][1] <= 32
    assert p["pos"][1] + p["size"][1] / 2 == pytest.approx(20)


def test_a_cylinder_pulled_at_its_side_gets_a_larger_diameter(rig):
    rig.desk.delete()
    rig.desk.add("cylinder", at={"x": 0, "y": 0})
    rig.sync()
    rig.drag(rig.at(0, -14.9, 20), rig.at(0, -25, 20))
    s = rig.desk.parts[0]["size"]
    assert s[0] == s[1] and s[0] > 40 and s[2] == 40


def test_move_and_lift(rig):
    rig.press('#clay [data-tool="move"]')
    assert rig.desk.tool == "move"
    rig.drag(rig.at(0, 0, 40), rig.at(30, 10, 40))
    assert rig.desk.parts[0]["pos"] == [pytest.approx(30, abs=1), pytest.approx(10, abs=1), 20]
    rig.press('#clay [data-tool="lift"]')
    a = rig.at(30, 10, 40)
    rig.drag(a, [a[0], a[1] - 0.12])
    p = rig.desk.parts[0]
    assert p["pos"][2] > 30 and p["size"] == [40, 40, 40]


def test_a_body_moved_near_the_middle_of_another_lands_in_it(rig):
    rig.desk.add("cylinder", at={"x": 60, "y": 0})
    rig.desk.set_tool("move")
    rig.sync()
    rig.press("#clay [data-view]")
    rig.drag(rig.at(60, 0, 40), rig.at(1, 1, 40))
    assert rig.desk.parts[1]["pos"][:2] == [0, 0]


def test_turning_goes_in_steps_of_fifteen_degrees(rig):
    rig.desk.set_tool("turn")
    rig.sync()
    a = rig.at(0, 0, 40)
    rig.drag(a, [a[0] + 66 / 1600, a[1]])
    q = rig.desk.parts[0]["quat"]
    assert q[2] == pytest.approx(0.382683, abs=1e-5) and q[3] == pytest.approx(0.92388, abs=1e-5)


def test_a_hole_inside_a_body_can_be_grabbed(rig):
    rig.desk.add("sphere", "cut", {"diameter": 10})
    rig.sync()
    rig.desk.set_tool("move")
    rig.sync()
    rig.drag(rig.at(0, 0, 20), rig.at(12, 0, 20))
    assert rig.desk.parts[0]["pos"] == [0, 0, 20] and rig.desk.parts[1]["pos"][0] >= 10


def test_a_pinch_beside_the_body_turns_only_the_view(rig):
    before, yaw = rig.desk.scene(), rig.page.evaluate("window.VORTIS.clay.C.yaw")
    rig.drag([0.2, 0.75], [0.3, 0.75])
    assert rig.desk.scene() == before
    assert rig.page.evaluate("window.VORTIS.clay.C.yaw") != yaw


def test_a_hand_the_camera_loses_leaves_the_shape_as_it_was(rig):
    end = rig.at(0, 0, 60)
    rig.drag(rig.at(0, 0, 40), end, let_go=False)
    rig.hand(0.9, 0.9, False, end="cancel", cancel=True)
    rig.sync()
    assert 57 <= rig.desk.parts[0]["size"][2] <= 63
    assert rig.desk.undo() and rig.desk.parts[0]["size"][2] == 40


def test_two_hands_stretch_across_up_or_all_over(rig):
    rig.two(.4, .5, .6, .5)
    rig.two(.35, .5, .65, .5)
    rig.two()
    rig.sync()
    s = rig.desk.parts[0]["size"]
    assert sorted(s) == [40, 40, 60] and s[2] == 40
    rig.desk.undo()
    rig.sync()
    rig.two(.5, .4, .5, .6)
    rig.two(.5, .3, .5, .7)
    rig.two()
    rig.sync()
    assert rig.desk.parts[0]["size"] == [40, 40, 80]
    rig.desk.undo()
    rig.sync()
    rig.two(.45, .4, .55, .6)
    rig.two(.4, .3, .6, .7)
    rig.two()
    rig.sync()
    assert rig.desk.parts[0]["size"] == [80, 80, 80]


def test_voice_during_a_drag_does_not_fight_the_hand(rig):
    rig.drag(rig.at(0, 0, 40), rig.at(0, 0, 60), let_go=False)
    rig.desk.add("sphere")
    rig.apply(clay=STATE.get("clay"))
    end = rig.at(0, 0, 60)
    rig.hand(*end, False)
    rig.sync()
    assert len(rig.desk.parts) == 2 and rig.desk.parts[0]["size"][2] > 55


def test_buttons_work_by_hand(rig):
    rig.press('#clay [data-add="cylinder"]')
    assert [p["kind"] for p in rig.desk.parts] == ["box", "cylinder"]
    rig.press('#clay [data-op="role"]')
    assert rig.desk.parts[1]["role"] == "cut"
    rig.press('#clay [data-op="delete"]')
    assert len(rig.desk.parts) == 1
    rig.press('#clay [data-op="undo"]')
    assert len(rig.desk.parts) == 2
    rig.press('#clay [data-op="close"]')
    assert not clay.is_open() and not rig.page.is_visible("#clay")


def test_the_mouse_can_do_the_same(rig):
    rig.apply(pointer=None)
    a, b = rig.at(0, 0, 40), rig.at(0, 0, 60)
    m = rig.page.mouse
    m.move(a[0] * 1600, a[1] * 900)
    m.down()
    m.move(b[0] * 1600, b[1] * 900, steps=6)
    rig.page.wait_for_timeout(60)
    m.up()
    rig.sync()
    assert 57 <= rig.desk.parts[0]["size"][2] <= 63
    rig.page.click('#clay [data-op="copy"]')
    rig.sync()
    assert len(rig.desk.parts) == 2


def test_a_pinch_outside_the_desk_still_opens_the_menu(rig):
    rig.hand(0.03, 0.5, False)
    rig.hand(0.03, 0.5, True)
    assert rig.page.evaluate("window.VORTIS.menuState().open")
    rig.hand(0.03, 0.5, False)
    rig.page.evaluate("window.VORTIS.closeMenu()")

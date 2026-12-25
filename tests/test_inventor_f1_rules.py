"""F1 rule checks on made-up geometry; real Inventor is not needed. The limits are repeated here on purpose."""
import math
from types import SimpleNamespace as NS

import pytest

from core.inventor import f1_rules as f1, refs
from core.inventor.enums import PART_DOCUMENT
from core.inventor.f1_watch import F1Watch
from core.inventor.ops import ModelError


class Coll(list):
    Count = property(len)

    def Item(self, i):
        return self[i - 1]


def P(p):
    return NS(X=p[0] / 10, Y=p[1] / 10, Z=p[2] / 10)


def facets(tris):
    xyz = [v / 10 for t in tris for p in t for v in p]
    return NS(CalculateFacets=lambda tol: (3 * len(tris), len(tris), xyz, [], list(range(1, 3 * len(tris) + 1))))


def prism(outline, x0, x1):
    """Closed prism along x from an outline in (y, z)."""
    a, b = [(x0, *p) for p in outline], [(x1, *p) for p in outline]
    n, tris = len(outline), []
    for i in range(n):
        j = (i + 1) % n
        tris += [(a[i], a[j], b[j]), (a[i], b[j], b[i])]
    for i in range(1, n - 1):
        tris += [(a[0], a[i], a[i + 1]), (b[0], b[i], b[i + 1])]
    return tris


def box(lo, hi):
    return prism([(lo[1], lo[2]), (hi[1], lo[2]), (hi[1], hi[2]), (lo[1], hi[2])], lo[0], hi[0])


def app_of(tris, points=None, material="Aluminum 7075-T6", key="K"):
    marks = Coll(NS(Name=n, Point=P(p)) for n, p in (points or {}).items())
    cd = NS(SurfaceBodies=Coll([NS(IsSolid=True, Faces=Coll([facets(tris)]))]), WorkPoints=marks, WorkAxes=Coll(),
            ModelGeometryVersion="1")
    doc = NS(DocumentType=PART_DOCUMENT, DisplayName="deo", InternalName=key, ComponentDefinition=cd,
             ActiveMaterial=NS(DisplayName=material))
    return NS(ActiveDocument=doc)


def of(findings, what):
    return next(f for f in findings if f.what == what)


# --- disc ---

def ring(r, h0, h1, concave=False, closed=True):
    end = (r, 0, 0) if closed else (0, r, 0)
    edges = [NS(center=(0, 0, h), radius=r, axis=(0, 0, 1), start=(r, 0, 0), end=end) for h in (h0, h1)]
    return NS(type="cylinder", concave=concave, radius=r, diameter=2 * r, axis=(0, 0, 1), origin=(0, 0, h0),
              normal=None, edges=edges)


def disc(monkeypatch, faces, kind="front_brake_disc"):
    monkeypatch.setattr(refs, "Topology", lambda cd, tg=None: NS(faces=faces))
    return f1.check(app_of(box((0, 0, 0), (1, 1, 1))), kind)


@pytest.mark.parametrize("kind,diameter,status", [
    ("front_brake_disc", 325, f1.OK), ("front_brake_disc", 345, f1.OK), ("front_brake_disc", 345.01, f1.FAIL),
    ("front_brake_disc", 324.99, f1.FAIL), ("rear_brake_disc", 280, f1.OK), ("rear_brake_disc", 330, f1.FAIL)])
def test_disc_diameter_limits_differ_by_axle(monkeypatch, kind, diameter, status):
    assert of(disc(monkeypatch, [ring(diameter / 2, 0, 32)], kind), "diameter").status == status


def test_disc_thickness_with_and_without_a_hub(monkeypatch):
    assert of(disc(monkeypatch, [ring(170, 0, 34)]), "thickness").status == f1.OK
    assert of(disc(monkeypatch, [ring(170, 0, 34.1)]), "thickness").status == f1.FAIL
    assert of(disc(monkeypatch, [ring(170, 0, 32), ring(60, 0, 50)]), "thickness").status == f1.OPEN


def test_small_hole_fails_but_a_fillet_is_only_reported(monkeypatch):
    out = disc(monkeypatch, [ring(170, 0, 32), ring(1.2, 0, 32, concave=True)])
    assert of(out, "smallest round hole").status == f1.FAIL
    out = disc(monkeypatch, [ring(170, 0, 32), ring(1.25, 0, 32, True), ring(1.0, 0, 32, True, closed=False)])
    assert of(out, "smallest round hole").status == f1.OK
    assert of(out, "small rounded surfaces").status == f1.OPEN


# --- upright: wheel centre at y=770, inner rim plane 167 mm inboard, so YW=0 is y=603 ---

POINTS = {"front_wheel_center": (0, 770, 300), "front_lbj": (0, 640, 210), "front_ubj": (0, 640, 420),
          "front_tie_out": (80, 640, 250)}


def upright(monkeypatch, tris, points=POINTS, offset=167, tilt=0.0, **kw):
    axis = (0, math.cos(tilt), math.sin(tilt))
    seat = NS(type="cylinder", radius=40, axis=axis, origin=(0, 770, 300))
    monkeypatch.setattr(refs, "Topology", lambda cd, tg=None: NS(faces=[seat]))
    options = {} if offset is None else {"rim_offset": offset}
    return f1.check(app_of(tris, points, **kw), "front_upright", options)


def test_upright_inside_the_limits(monkeypatch):
    out = upright(monkeypatch, box((-50, 603, 200), (50, 700, 430)))
    assert not [f for f in out if f.status == f1.FAIL]
    assert of(out, "wheel origin from the car centre").detail.startswith("603.00")
    assert of(out, "joints inside the drum").status == f1.OPEN


def test_upright_inboard_only_inside_a_joint_sphere(monkeypatch):
    body = box((-50, 610, 200), (50, 700, 430))
    points = {**POINTS, "front_lbj": (0, 610, 210)}
    near = upright(monkeypatch, body + box((-5, 595, 205), (5, 612, 215)), points)
    assert of(near, "upright outboard of YW=0").status == f1.OK
    far = upright(monkeypatch, body + box((-5, 580, 205), (5, 612, 215)), points)
    assert of(far, "upright outboard of YW=0").status == f1.FAIL
    assert "23.00 mm inboard" in of(far, "upright outboard of YW=0").detail


def test_a_big_flat_face_with_corners_outboard_is_still_caught(monkeypatch):
    tri = [((-500, 610, 300), (500, 610, 300), (0, 590, 300))]
    points = {**POINTS, "front_lbj": (0, 602, 300)}
    out = upright(monkeypatch, box((-50, 610, 200), (50, 700, 430)) + tri, {**points, "front_lbj": (0, 604, 300)})
    assert of(out, "upright outboard of YW=0").status == f1.FAIL


def test_joint_too_low_or_inboard_fails(monkeypatch):
    body = box((-50, 603, 200), (50, 700, 430))
    low = upright(monkeypatch, body, {**POINTS, "front_lbj": (0, 640, 199)})
    assert of(low, "joint lbj").status == f1.FAIL
    inboard = upright(monkeypatch, body, {**POINTS, "front_ubj": (0, 600, 420)})
    assert of(inboard, "joint ubj").status == f1.FAIL
    rod = upright(monkeypatch, body, {**POINTS, "front_rod_out": (0, 590, 250)})
    assert of(rod, "joint rod_out").status == f1.OPEN


def test_wheel_tilt_is_followed(monkeypatch):
    # the axis drops 3 degrees outboard-to-inboard, so a high joint moves relative to the rim plane
    out = upright(monkeypatch, box((-50, 640, 200), (50, 700, 430)), tilt=math.radians(3))
    t = math.radians(3)
    expect = (770 - 640) * math.cos(t) - (420 - 300) * math.sin(t) - 167
    assert f"YW {expect:.2f}" in of(out, "joint ubj").detail


def test_upright_without_the_rim_plane_is_not_called_fine(monkeypatch):
    out = upright(monkeypatch, box((0, 0, 0), (1, 1, 1)), offset=None)
    assert of(out, "upright outboard of YW=0").status == f1.OPEN
    out = upright(monkeypatch, box((0, 0, 0), (1, 1, 1)), points={})
    assert "front_wheel_center is missing" in of(out, "joint positions").detail


@pytest.mark.parametrize("name,status", [
    ("Aluminum 7075-T6", f1.OK), ("Titanium 6Al-4V", f1.OK), ("Aluminum", f1.OPEN), ("Titanium", f1.OPEN),
    ("Steel AISI 4340", f1.FAIL), ("Carbon Fiber", f1.FAIL), ("Magnesium AZ80", f1.FAIL), ("Generic", f1.OPEN),
    ("Aluminum matrix composite", f1.OPEN), ("Copper Plate", f1.FAIL)])
def test_upright_material(monkeypatch, name, status):
    out = upright(monkeypatch, box((0, 603, 0), (1, 604, 1)), material=name)
    assert of(out, "material").status == status


def test_caliper_must_be_aluminium():
    tris = box((0, 0, 0), (1, 1, 1))
    assert f1.check(app_of(tris, material="Titanium 6Al-4V"), "brake_caliper")[0].status == f1.FAIL
    assert f1.check(app_of(tris), "brake_caliper")[0].status == f1.OK


# --- fairing ---

LINE = {"load_line_in": (0, 0, 0), "load_line_out": (400, 0, 0)}


def ellipse(major, minor, turn=0.0, n=360):
    pts = [(major / 2 * math.cos(t), minor / 2 * math.sin(t)) for t in (2 * math.pi * i / n for i in range(n))]
    return [(y * math.cos(turn) - z * math.sin(turn), y * math.sin(turn) + z * math.cos(turn)) for y, z in pts]


def fairing(outline, kind="rear_suspension_fairing", points=LINE):
    return f1.check(app_of(prism(outline, 0, 400), points), kind)


def test_fairing_inside_the_limits_whatever_its_angle():
    for turn in (0.0, 0.3, 1.1):
        out = fairing(ellipse(90, 30, turn))
        assert not [f for f in out if f.status == f1.FAIL]
        assert of(out, "aspect ratio").status == of(out, "axis of symmetry").status == f1.OK
        assert of(out, "largest dimension").detail.startswith("90.00")


def test_fairing_too_long_too_thin_or_off_the_line():
    assert of(fairing(ellipse(101, 40)), "largest dimension").status == f1.FAIL
    assert of(fairing(ellipse(90, 25)), "aspect ratio").status == f1.FAIL
    assert of(fairing(ellipse(100, 40)), "largest dimension").status == f1.OPEN
    away = [(y, z + 30) for y, z in ellipse(90, 30)]
    assert of(fairing(away), "load line inside the section").status == f1.FAIL
    assert of(fairing(away, "front_suspension_fairing"), "load line inside the section").status == f1.OPEN


def test_fairing_without_symmetry_fails_and_gives_no_aspect_ratio():
    out = fairing([(-40, 0), (40, 0), (40, 5), (-10, 25)])
    assert of(out, "axis of symmetry").status == f1.FAIL
    assert of(out, "major axis and aspect ratio").status == f1.OPEN


def test_fairing_needs_its_load_line():
    assert of(fairing(ellipse(90, 30), points={}), "cross-section").status == f1.OPEN


# --- report and repeated checks ---

def test_report_names_article_source_and_what_was_not_checked(monkeypatch):
    text = f1.describe("front_brake_disc", disc(monkeypatch, [ring(180, 0, 32)]))
    assert "C11.3.3" in text and "Issue 05" in text and "NOT checked" in text and "360.00 mm" in text


@pytest.fixture
def watch(tmp_path):
    clock = [0.0]
    w = F1Watch(tmp_path / "f1.json", clock=lambda: clock[0])
    w.tick = lambda app: (clock.__setitem__(0, clock[0] + 4), w.poll(app))[1]
    return w


def edit(app, version, material):
    app.ActiveDocument.ComponentDefinition.ModelGeometryVersion = version
    app.ActiveDocument.ActiveMaterial.DisplayName = material


def test_hand_edit_is_checked_once_it_settles_and_said_only_when_the_result_changes(watch):
    app = app_of(box((0, 0, 0), (1, 1, 1)))
    assert watch.tick(app) is None
    watch.command(app, {"part": "brake_caliper"})
    assert watch.tick(app) is None
    edit(app, "2", "Steel")
    assert watch.tick(app) is None
    text, aloud = watch.tick(app)
    assert aloud and "C15.3.7" in text and "Not checked: 2" in text
    assert watch.tick(app) is None
    edit(app, "3", "Steel")
    watch.tick(app)
    assert watch.tick(app)[1] is False
    edit(app, "4", "Aluminum 7075")
    watch.tick(app)
    assert watch.tick(app)[1] is True


def test_part_is_remembered_and_can_be_dropped(watch):
    app = app_of(box((0, 0, 0), (1, 1, 1)))
    with pytest.raises(ModelError, match="which F1 part"):
        watch.command(app, {})
    watch.command(app, {"part": "brake_caliper"})
    again = F1Watch(watch.path)
    edit(app, "2", "Steel")
    assert "1 not allowed" in again.after_step(app)
    assert again.after_step(app) == ""
    assert again.after_step(app_of([], key="other")) == ""
    again.command(app, {"part": "none"})
    assert F1Watch(watch.path).parts == {}


def test_failed_check_after_a_step_is_said(watch, monkeypatch):
    app = app_of(box((0, 0, 0), (1, 1, 1)))
    watch.command(app, {"part": "brake_caliper"})
    edit(app, "2", "Steel")
    app.ActiveDocument.ComponentDefinition.SurfaceBodies = Coll()
    assert "NOT checked" in watch.after_step(app)


def test_service_adds_the_result_to_its_own_step(tmp_path):
    from core.inventor.com import ComWorker
    from core.inventor.service import InventorService

    app = app_of(box((0, 0, 0), (1, 1, 1)))
    app.Caption = "Inventor"
    svc = InventorService(ComWorker(connect=lambda launch: app))
    svc._f1 = F1Watch(tmp_path / "f1.json")
    assert "NOT checked" in svc.run("f1_check", {"part": "brake_caliper"})

    def change(app, action, p):
        edit(app, "2", "Steel")
        return "Done."

    svc._run = change
    assert svc.run("material", {}).startswith("Done. F1 rules, brake caliper: 1 not allowed")

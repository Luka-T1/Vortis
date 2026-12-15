import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.inventor import axes, ops


class V:
    def __init__(self, x, y, z):
        self.X, self.Y, self.Z = x, y, z


class Cam:
    def __init__(self, up):
        self.UpVector = V(*up)
        self.Eye = V(10, 10, 10)
        self.Target = V(0, 0, 0)
        self.applied = False

    def Apply(self):
        self.applied = True

    ApplyWithoutTransition = Apply


class TG:
    def CreatePoint(self, x, y, z):
        return V(x, y, z)

    def CreateUnitVector(self, x, y, z):
        return V(x, y, z)


class View:
    def __init__(self, up):
        self.Camera = Cam(up)

    def Fit(self):
        pass


class TopCamera:
    def __init__(self, top):
        self.top, self.Target, self.Eye = top, V(0, 0, 0), V(5, 5, 5)

    def __setattr__(self, key, value):
        object.__setattr__(self, key, value)
        if key == "ViewOrientationType" and value == 10754:
            object.__setattr__(self, "Eye", V(*self.top))


class App:
    def __init__(self, top, up=(0, 1, 0)):
        self.ActiveView = View(up)
        self.TransientGeometry = TG()
        self.TransientObjects = type("T", (), {"CreateCamera": lambda s: TopCamera(top)})()
        self.ActiveDocument = type("D", (), {"ComponentDefinition": object()})()


class Planes:
    def __init__(self):
        self.used = []

    def Item(self, i):
        self.used.append(i)
        return i


class Sketches:
    def Add(self, base):
        return base


class CD:
    def __init__(self):
        self.WorkPlanes = Planes()
        self.Sketches = Sketches()


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    monkeypatch.delenv("VORTIS_INVENTOR_UP", raising=False)
    axes.reset()
    yield
    axes.reset()


def test_detects_y_up_from_the_top_view():
    assert axes.configure(App((0, 1, 0))) == "y"
    assert axes.describe()["verified"] is True


def test_z_up_model_seen_from_above_is_still_z_up():
    assert axes.configure(App((0, 0, 1))) == "z"


def test_next_document_does_not_inherit_the_axis():
    axes.configure(App((0, 1, 0)))
    broken = App((0, 0, 1))
    broken.TransientObjects = None
    assert axes.configure(broken) == "z"
    assert axes.describe()["verified"] is False


def test_unclear_top_view_keeps_default_unverified():
    assert axes.configure(App((0, 0.7, 0.7))) == "z"
    assert axes.describe()["verified"] is False


def test_override_wins_over_the_document(monkeypatch):
    monkeypatch.setenv("VORTIS_INVENTOR_UP", "z")
    assert axes.configure(App((0, 1, 0))) == "z"
    assert axes.describe()["source"] == "config"


def test_top_view_y_up():
    app = App((0, 1, 0))
    axes.configure(app)
    ops.set_view(app, "top")
    c = app.ActiveView.Camera
    assert c.Eye.Y > c.Target.Y and abs(c.Eye.Z) < 1e-9
    assert c.UpVector.Z == -1 and c.applied


def test_top_view_z_up():
    app = App((0, 0, 1))
    axes.configure(app)
    ops.set_view(app, "top")
    c = app.ActiveView.Camera
    assert c.Eye.Z > c.Target.Z and c.UpVector.Y == 1


@pytest.mark.parametrize("axis", ["y", "z"])
def test_holes_stay_on_the_face_the_body_is_built_to(axis):
    axes.configure(None, axis)
    cd = CD()
    ops.sketch_plane(cd, "xy", 0, "top")
    assert cd.WorkPlanes.used == [ops.PLANES["xy"]]

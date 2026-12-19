"""Suspension points read from named work points, without Inventor: frames, assemblies, refusals, and the way into a setup."""
from types import SimpleNamespace as NS

import pytest

from core.formula import setup as setups
from core.formula.desk import Desk
from core.inventor import hardpoints
from core.inventor.com import InventorUnavailable
from core.inventor.ops import ModelError

KNOWN = setups.POINTS + setups.ROD_POINTS


class Vec:
    def __init__(self, x, y, z):
        self.X, self.Y, self.Z = x, y, z

    def Copy(self):
        return Vec(self.X, self.Y, self.Z)

    def TransformBy(self, shift):
        self.X, self.Y, self.Z = self.X + shift[0], self.Y + shift[1], self.Z + shift[2]


class Items:
    def __init__(self, items):
        self.items, self.Count = items, len(items)

    def Item(self, i):
        return self.items[i - 1]


def definition(points, axes=()):
    return NS(WorkPoints=Items([NS(Name=n, Point=Vec(*(c / 10 for c in p))) for n, p in points]),
              WorkAxes=Items([NS(Name=n, Line=NS(Direction=Vec(*d))) for n, d in axes]))


def part(points, axes=()):
    return NS(ComponentDefinition=definition(points, axes), DocumentType=hardpoints.PART, DisplayName="deo")


def assembly(*placed):
    cd = definition([])
    cd.Occurrences = NS(AllLeafOccurrences=Items([NS(Suppressed=off, Definition=definition(p), Transformation=t, Name=f"deo:{i}")
                                                  for i, (p, t, off) in enumerate(placed)]))
    return NS(ComponentDefinition=cd, DocumentType=hardpoints.ASSEMBLY, DisplayName="sklop")


def read(doc):
    rows, note = hardpoints.read(NS(ActiveDocument=doc), KNOWN)
    return {(r["axle"], r["point"]): pytest.approx([r["x"], r["y"], r["z"]]) for r in rows}, note


def test_z_up_part_counts_x_from_the_wheel_centre():
    got, note = read(part([("front_wheel_center", (1500, 600, 203)), ("Front_LBJ", (1508, 570, 118)), ("Center Point", (0, 0, 0))],
                          [("front_rocker_axis", (1, 0, 0))]))
    assert got == {("front", "wheel_center"): [0, 600, 203], ("front", "lbj"): [8, 570, 118], ("front", "rocker_axis"): [1, 0, 0]}
    assert "Z je gore" in note


def test_y_up_part_is_turned_into_vehicle_axes():
    got, note = read(part([("front_wheel_center", (600, 203, 0)), ("front_lbj", (570, 118, 8))], [("front_rocker_axis", (0, 0, 1))]))
    assert got == {("front", "wheel_center"): [0, 600, 203], ("front", "lbj"): [8, 570, 118], ("front", "rocker_axis"): [1, 0, 0]}
    assert "Y je gore" in note


def test_assembly_uses_the_placement_and_skips_suppressed_parts():
    got, _ = read(assembly(([("front_wheel_center", (0, 600, 203))], (0, 0, 0), False),
                           ([("rear_wheel_center", (0, 585, 203)), ("rear_lbj", (0, 560, 120))], (-155, 0, 0), False),
                           ([("front_wheel_center", (0, 500, 203))], (0, 0, 0), True)))
    assert got == {("front", "wheel_center"): [0, 600, 203], ("rear", "wheel_center"): [0, 585, 203], ("rear", "lbj"): [0, 560, 120]}


@pytest.mark.parametrize("doc, said", [
    (None, "otvori deo"),
    (part([("Center Point", (0, 0, 0))]), "nema radnih tačaka"),
    (part([("front_lbj", (8, 570, 118))]), "nedostaje tačka"),
    (part([("front_wheel_center", (0, 600, 203)), ("rear_lbj", (0, 560, 120))]), "rear_wheel_center"),
    (part([("front_wheel_center", (0, 60, 20))]), "očekivanom mestu"),
    (assembly(([("front_wheel_center", (0, 600, 203))], (0, 0, 0), False),
              ([("front_wheel_center", (0, 600.2, 203))], (0, 0, 0), False)), "nije na istom mestu")])
def test_unusable_documents_are_refused_with_the_reason(doc, said):
    with pytest.raises(ModelError, match=said):
        hardpoints.read(NS(ActiveDocument=doc), KNOWN)


def desk_on(tmp_path, doc):
    d = Desk(home=tmp_path)
    d.inventor = lambda job, launch=False, timeout=None: job(NS(ActiveDocument=doc))
    return d


def test_inventor_points_become_a_proposal_that_waits_for_yes(tmp_path):
    d = desk_on(tmp_path, part([("front_wheel_center", (0, 600, 203)), ("front_ubj", (-6, 550, 290))]))
    before = list(d.setup["front"]["ubj"])
    said = d.command("uvezi tačke iz Inventora")
    assert "Setup još nije promenjen" in said and d.setup["front"]["ubj"] == before
    d.command("primeni predlog")
    assert d.setup["front"]["ubj"] == pytest.approx([-6, 550, 290])


def test_missing_inventor_is_said_and_changes_nothing(tmp_path):
    def gone(job, launch=False, timeout=None):
        raise InventorUnavailable("Inventor nije pokrenut")

    d = Desk(home=tmp_path)
    d.inventor = gone
    before = str(d.setup)
    assert "Inventor nije pokrenut" in d.command("uvezi tačke iz Inventora") and str(d.setup) == before and d.proposal is None


def test_com_failure_is_said_and_changes_nothing(tmp_path):
    class com_error(Exception):
        pass

    def broken(job, launch=False, timeout=None):
        raise com_error(-2147352567, "Exception occurred.", (0, None, "dokument je zaključan", None, 0, 0), None)

    d = Desk(home=tmp_path)
    d.inventor = broken
    assert "dokument je zaključan" in d.command("uvezi tačke iz Inventora") and d.proposal is None

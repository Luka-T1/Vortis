import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.inventor import ops
from core.inventor.com import ComWorker
from core.inventor.service import InventorService
from tests.test_inventor import Coll, Model


class Rig(Model):
    def __init__(self):
        super().__init__()
        rig = self
        cd = self.ActiveDocument.ComponentDefinition
        self.circles = []
        sketches = type(cd).Sketches

        class Circles:
            def AddByCenterRadius(self, c, r):
                rig.circles.append((round(c.X * 10, 2), round(c.Y * 10, 2), round(r * 20, 2)))
                rig.last_sketch.shape = ("circle", c, r)

        class Images:
            def Add(self, path, at, link):
                img = type("Img", (), {"Width": 10.0, "Height": 5.0})()
                rig.log.append(("image", path, link))
                rig.image = img
                return img

        add = sketches.Add

        def make(plane):
            sk = add(plane)
            sk.SketchCircles = Circles()
            sk.SketchImages = Images()
            rig.last_sketch = sk
            return sk

        sketches.Add = make

        class Mirrors:
            def CreateDefinition(self, parents, plane):
                return ("def", parents.Count, plane)

            def Add(self, *a):
                raise TypeError("Type mismatch.")

            def AddByDefinition(self, d):
                rig.log.append(("mirror", d))
                rig.ActiveDocument.ComponentDefinition.Features.append(d)

        cd.Features.MirrorFeatures = Mirrors()
        self.TransientObjects = type("TO", (), {"CreateEdgeCollection": staticmethod(Coll),
                                                "CreateObjectCollection": staticmethod(Coll)})()

        class Assets(Coll):
            def Item(self, key):
                if isinstance(key, int):
                    return self[key - 1]
                for a in self:
                    if a.DisplayName == key:
                        return a
                raise KeyError(key)

        class Asset:
            def __init__(self, name):
                self.DisplayName = name

            def CopyTo(self, doc):
                doc.MaterialAssets.append(self)
                return self

        doc = self.ActiveDocument
        type(doc).MaterialAssets = Assets()
        type(doc).ActiveMaterial = None
        type(doc).Update = lambda self: rig.log.append(("update",))
        self.ActiveMaterialLibrary = type("Lib", (), {"MaterialAssets": Assets([Asset("Titanium 6Al-4V"),
                                                                                  Asset("Steel")])})()
        type(cd.MassProperties).CenterOfMass = property(lambda s: type("C", (), {"X": 1.0, "Y": 2.0, "Z": 0.5})())


class ToolsTest(unittest.TestCase):
    def setUp(self):
        self.app = Rig()
        self.svc = InventorService(ComWorker(connect=lambda launch: self.app))
        self.svc.run("extrude", {"shape": "rectangle", "width": "120", "depth": "60", "distance": "8"})

    def test_summary_reports_the_box(self):
        self.assertEqual(ops.summary(self.app)["box_mm"], [[-60.0, -30.0, 0.0], [60.0, 30.0, 8.0]])

    def test_lighten_cuts_one_feature_of_standard_holes_inside_the_face(self):
        out = self.svc.run("lighten")
        self.assertIn("Done", out)
        self.assertEqual(self.app.log[-2][:3], ("extrude", "circle", ops.CUT))
        self.assertGreater(len(self.app.circles), 1)
        d = self.app.circles[0][2]
        for x, y, dia in self.app.circles:
            self.assertEqual(dia, d)
            self.assertLessEqual(abs(x) + d / 2, 60 - 3)
            self.assertLessEqual(abs(y) + d / 2, 30 - 3)

    def test_plan_circle_becomes_a_standard_hole_where_it_was_drawn(self):
        ring = [(20 + 3.3 * math.cos(i / 30 * 6.283), 10 + 3.3 * math.sin(i / 30 * 6.283)) for i in range(31)]
        out = self.svc.run("plan", {"points": ring, "tool": "draw"})
        self.assertIn("Done: hole M6 clearance", out)
        self.assertEqual(self.app.circles[-1], (20.0, 10.0, 6.6))

    def test_fillet_proposes_its_own_radius(self):
        out = self.svc.run("fillet", {"edges": "vertical"})
        self.assertIn(("fillet", 4, "1 mm"), self.app.log)
        self.assertIn("Done", out)

    def test_mirror_uses_the_last_feature(self):
        self.svc.run("hole", {"diameter": "6.6", "x": "30"})
        out = self.svc.run("mirror", {"plane": "yz"})
        self.assertIn("mirrored across YZ", out)
        self.assertEqual(self.app.log[-2][1][:2], ("def", 1))

    def test_material_copies_from_the_library(self):
        out = self.svc.run("material", {"material": "ti64"})
        self.assertIn("Material Titanium 6Al-4V.", out)
        self.assertEqual(self.app.ActiveDocument.ActiveMaterial.DisplayName, "Titanium 6Al-4V")
        self.assertIn("Not done", self.svc.run("material", {"material": "wood"}))

    def test_material_names_the_fallback_it_used(self):
        out = self.svc.run("material", {"material": "steel4340"})
        self.assertIn("Material Steel, the closest to steel 4340 in this library", out)

    def test_material_does_not_take_carbon_steel_for_carbon_fibre(self):
        lib = self.app.ActiveMaterialLibrary.MaterialAssets
        lib.append(type(lib[0])("Steel, Carbon"))
        out = self.svc.run("material", {"material": "cfrp"})
        self.assertIn("Not done: carbon fibre is not in the material library", out)

    def test_bounds_follow_the_bodies_not_sketch_images(self):
        def box(lo, hi):
            return type("B", (), {"MinPoint": type("P", (), dict(zip("XYZ", lo)))(),
                                  "MaxPoint": type("P", (), dict(zip("XYZ", hi)))()})()

        body = type("Body", (), {"RangeBox": box((-6, -4, 0), (6, 4, 1))})()
        bodies = type("Bodies", (), {"Count": 1, "Item": lambda self, i: body})()
        cd = type("CD", (), {"SurfaceBodies": bodies, "RangeBox": box((-6, -4, 0), (10.6, 6, 1))})()
        self.assertEqual(ops.bounds(cd), ((-6, -4, 0), (6, 4, 1)))

    def test_cut_regions_skip_the_outer_faces(self):
        def box(lo, hi):
            return type("B", (), {"MinPoint": type("P", (), dict(zip("XYZ", lo)))(),
                                  "MaxPoint": type("P", (), dict(zip("XYZ", hi)))()})()

        def face(lo, hi):
            return type("F", (), {"Evaluator": type("E", (), {"RangeBox": box(lo, hi)})()})()

        faces = [face((-6, -4, 1), (6, 4, 1)), face((-6, -4, 0), (-6, 4, 1)),
                 face((2, 1, 0), (2.8, 1.8, 1)), face((-1, -1, 0.4), (1, 1, 0.4))]
        coll = type("Faces", (), {"Count": len(faces), "Item": lambda self, i: faces[i - 1]})()
        body = type("Body", (), {"RangeBox": box((-6, -4, 0), (6, 4, 1)), "Faces": coll})()
        bodies = type("Bodies", (), {"Count": 1, "Item": lambda self, i: body})()
        cd = type("CD", (), {"SurfaceBodies": bodies})()
        self.assertEqual(ops.cut_regions(cd), [(20, 10, 28, 18), (-10, -10, 10, 10)])

    def test_timeout_says_inventor_is_still_busy(self):
        def slow(*a, **k):
            raise TimeoutError()

        self.svc.worker.call = slow
        out = self.svc.run("fillet", {"edges": "vertical"})
        self.assertIn("Inventor is still busy with fillet after 2 minutes", out)
        self.assertNotIn("refused", out)

    def test_mass_reads_centre_of_mass(self):
        out = self.svc.run("mass")
        self.assertIn("centre of mass 10 / 20 / 5 mm", out)

    def test_image_is_placed_and_scaled(self):
        out = self.svc.run("image", {"path": "C:/ref.png", "width": "200", "on": "top"})
        self.assertIn("200 mm wide", out)
        self.assertEqual(self.app.image.Width, 20.0)
        self.assertEqual(self.app.image.Height, 10.0)


if __name__ == "__main__":
    unittest.main()

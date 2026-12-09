import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.inventor import ops
from core.inventor.com import ComWorker
from core.inventor.service import InventorService


class P:
    def __init__(self, x=0.0, y=0.0, z=0.0):
        self.X, self.Y, self.Z = x, y, z


class Box:
    def __init__(self, lo, hi):
        self.MinPoint, self.MaxPoint = P(*lo), P(*hi)


class Coll(list):
    @property
    def Count(self):
        return len(self)

    def Item(self, i):
        return self[i - 1]

    def Add(self, x):
        self.append(x)
        return x


class Geometry:
    CreatePoint2d = staticmethod(lambda x, y: P(x, y))
    CreatePoint = staticmethod(lambda x, y, z: P(x, y, z))
    CreateUnitVector = staticmethod(lambda x, y, z: P(x, y, z))


class Sketch:
    def __init__(self, log):
        self.log = log
        outer = self

        class Lines:
            def AddAsTwoPointRectangle(self, a, b):
                outer.shape = ("rect", a, b)

            def AddAsPolygon(self, n, c, e, inscribed):
                outer.shape = ("poly", n, c, e)

        class Circles:
            def AddByCenterRadius(self, c, r):
                outer.shape = ("circle", c, r)

        class Profiles:
            def AddForSolid(self):
                return outer

        self.SketchLines, self.SketchCircles, self.Profiles = Lines(), Circles(), Profiles()


class Model:
    def __init__(self):
        self.log = []
        self.body = None
        model = self

        class Def:
            def __init__(self, profile, op):
                self.profile, self.op = profile, op

            def SetDistanceExtent(self, e, d):
                self.extent = (e, d)

            def SetThroughAllExtent(self, d):
                self.extent = ("through", d)

        class Extrudes:
            def CreateExtrudeDefinition(self, profile, op):
                return Def(profile, op)

            def Add(self, d):
                model.log.append(("extrude", d.profile.shape[0], d.op, d.extent))
                if d.profile.shape[0] == "rect" and model.body is None:
                    a, b = d.profile.shape[1], d.profile.shape[2]
                    h = float(d.extent[0].split()[0]) / 10
                    model.body = ((a.X, a.Y, 0.0), (b.X, b.Y, h))
                model.features.append(d)

        class Fillets:
            def AddSimple(self, edges, r):
                model.log.append(("fillet", edges.Count, r))
                model.features.append(r)

        class Features(Coll):
            pass

        self.features = Features()
        self.features.ExtrudeFeatures = Extrudes()
        self.features.FilletFeatures = Fillets()

        class Planes(Coll):
            def AddByPlaneAndOffset(self, base, off):
                model.log.append(("plane", off))
                return type("WP", (), {"Visible": True})()

        class SketchSet:
            def Add(self, plane):
                return Sketch(model.log)

        class Edge:
            def __init__(self, lo, hi):
                self.StartVertex = type("V", (), {"Point": type("P", (), dict(X=lo[0], Y=lo[1], Z=lo[2]))})()
                self.StopVertex = type("V", (), {"Point": type("P", (), dict(X=hi[0], Y=hi[1], Z=hi[2]))})()

        class Body:
            @property
            def Edges(self):
                (x0, y0, z0), (x1, y1, z1) = model.body
                es = Coll()
                for z in (z0, z1):
                    es += [Edge((x0, y0, z), (x1, y0, z)), Edge((x1, y0, z), (x1, y1, z)),
                           Edge((x0, y1, z), (x1, y1, z)), Edge((x0, y0, z), (x0, y1, z))]
                for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
                    es.append(Edge((x, y, z0), (x, y, z1)))
                return es

        class Bodies:
            @property
            def Count(self):
                return 1 if model.body else 0

            def Item(self, i):
                return Body()

        class MassProps:
            @property
            def Volume(self):
                (x0, y0, z0), (x1, y1, z1) = model.body
                return (x1 - x0) * (y1 - y0) * (z1 - z0)

            @property
            def Mass(self):
                return self.Volume * 0.00785

        class CD:
            Features = self.features
            WorkPlanes = Planes([object(), object(), object()])
            Sketches = SketchSet()
            SurfaceBodies = Bodies()
            MassProperties = MassProps()

            @property
            def RangeBox(self):
                return Box(*model.body)

        class Doc:
            DocumentType = ops.PART_DOCUMENT
            DisplayName = "Deo1.ipt"
            ComponentDefinition = CD()

        class Tx:
            def End(self):
                model.log.append(("tx", "end"))

            def Abort(self):
                model.log.append(("tx", "abort"))

        class TM:
            def StartTransaction(self, doc, name):
                model.log.append(("tx", name))
                return Tx()

        self.ActiveDocument = Doc()
        self.TransactionManager = TM()
        self.TransientGeometry = Geometry()
        self.TransientObjects = type("TO", (), {"CreateEdgeCollection": staticmethod(Coll)})()
        self.Caption = "Inventor"


class InventorTest(unittest.TestCase):
    def setUp(self):
        self.app = Model()
        self.svc = InventorService(ComWorker(connect=lambda launch: self.app))

    def test_box_then_hole_then_fillet(self):
        out = self.svc.run("extrude", {"shape": "rectangle", "width": "60", "depth": "40", "distance": "20"})
        self.assertIn("60 × 40 × 20 mm", out)
        self.assertIn(("extrude", "rect", ops.NEW_BODY, ("20 mm", ops.POSITIVE)), self.app.log)
        out = self.svc.run("hole", {"diameter": "8", "x": "10"})
        self.assertIn("Done", out)
        self.assertIn(("plane", 2.0), self.app.log)
        self.assertEqual(self.app.log[-2][:3], ("extrude", "circle", ops.CUT))
        self.assertEqual(self.app.log[-2][3], ("through", ops.NEGATIVE))
        out = self.svc.run("fillet", {"radius": "2", "edges": "vertical"})
        self.assertIn(("fillet", 4, "2 mm"), self.app.log)
        self.assertIn("3 features", out)

    def test_errors_are_spoken(self):
        self.assertIn("no body", self.svc.run("fillet", {"radius": "2"}))
        self.assertIn("Not done", self.svc.run("extrude", {"shape": "triangle", "width": "5", "distance": "5"}))
        self.assertIn(("tx", "abort"), self.app.log)

    def test_parameter_names_pass_through(self):
        self.assertEqual(ops.expr("wall"), "wall")
        self.assertEqual(ops.expr("12,5"), "12.5 mm")
        self.assertEqual(ops.expr(3, "deg"), "3 deg")

    def test_camera_motion_merges(self):
        self.svc.connected = True
        self.svc.camera("orbit", 0.01, 0.0)
        self.svc.camera("orbit", 0.02, 0.01)
        self.assertEqual(self.svc._orbit, [0.03, 0.01])


if __name__ == "__main__":
    unittest.main()

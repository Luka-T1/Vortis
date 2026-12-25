"""Check a part against the FIA Formula 1 technical regulations.

Every limit below was read from the FIA document named in SOURCE and carries its article. A rule that
cannot be measured on the part is reported as not checked, never as passed. The regulations also use
reference volumes (RV-*, RS-*) that exist only as FIA CAD files; those are not checked here.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

import numpy as np

from core.inventor import geom, hardpoints, measure
from core.inventor.ops import ModelError

SOURCE = "FIA 2027 F1 Regulations, Section C (Technical), Issue 05, 10 December 2026"
URL = ("https://www.fia.com/system/files/documents/"
       "fia_2027_f1_regulations_-_section_c_technical_-_iss_05_-_2026-12-10.pdf")

DISC_DIAMETER = {"front": (325.0, 345.0), "rear": (260.0, 280.0)}  # C11.3.3
DISC_THICKNESS = 34.0                                             # C11.3.2
DISC_COOLING_HOLE = 2.5                                           # C11.3.4
JOINT_LOWEST_ZW = {"front": -100.0, "rear": -40.0}                # C10.3.4(b)
MEMBER_JOINT_YW = 50.0                                            # C10.3.4(d)
UPRIGHT_JOINT_SPHERE = 25.0                                       # C10.6.3
WHEEL_ORIGIN_Y = {"front": 603.0, "rear": 525.0}                  # C10.10.1
FAIRING_DIMENSION = 100.0                                         # C3.17.3(c)(i)
FAIRING_OVER_MAJOR = 5.0                                          # C3.17.3(c)(ii)
FAIRING_ASPECT = 3.5                                              # C3.17.3(d)

KINDS = {"front_upright": "front upright", "rear_upright": "rear upright",
         "front_brake_disc": "front brake disc", "rear_brake_disc": "rear brake disc",
         "brake_caliper": "brake caliper",
         "front_suspension_fairing": "front suspension fairing",
         "rear_suspension_fairing": "rear suspension fairing"}
JOINTS = ("lbj", "ubj", "tie_out", "rod_out")
CENTER = "wheel_center"
LOAD_LINE = ("load_line_in", "load_line_out")

EPS = 1e-4
FACET_CM = 0.002
FACET_MM = FACET_CM * 10
SECTIONS = 25

OK, FAIL, OPEN = "ok", "fail", "not checked"


@dataclass(frozen=True)
class Finding:
    article: str
    what: str
    status: str
    detail: str

    def text(self) -> str:
        return f"{self.what} ({self.article}): {self.detail}"


def _judge(article: str, what: str, value: float, lo=None, hi=None, unit: str = " mm") -> Finding:
    good = (lo is None or value >= lo - EPS) and (hi is None or value <= hi + EPS)
    band = (f"{lo:g} to {hi:g}" if lo is not None and hi is not None
            else f"at most {hi:g}" if hi is not None else f"at least {lo:g}")
    return Finding(article, what, OK if good else FAIL, f"{value:.2f}{unit}, allowed {band}{unit}")


def _open(article: str, what: str, why: str) -> Finding:
    return Finding(article, what, OPEN, why)


# --- material ---------------------------------------------------------------------------------

_FAMILIES = (("plastic", r"\b(abs|nylon|plastic|polymer|pla|peek|polycarbonate|acetal|pom|rubber)\b"),
             ("steel", r"steel|\biron\b"), ("magnesium", r"magnesium"), ("copper alloy", r"copper|brass|bronze"),
             ("carbon composite", r"carbon fib|cfrp|\bcomposite"), ("titanium", r"titanium|\bti-?6"),
             ("aluminium", r"alumin"))
# Wrought grades without lithium or silver, so C15.2.1(b)(ii) (A) and (B) hold by composition.
_ALUMINIUM = r"\b(2014|2024|2618|6061|6082|7022|7050|7068|7075)\b"
_TITANIUM = r"6\s*al\s*-?\s*4\s*v|\bti-?64\b"


def family(name: str) -> tuple[str, bool]:
    """(material family or '', whether the exact grade is known to be permitted)."""
    n = name.lower()
    hits = [f for f, pattern in _FAMILIES if re.search(pattern, n)]
    if len(hits) != 1:
        return "", False
    grade = {"aluminium": _ALUMINIUM, "titanium": _TITANIUM}.get(hits[0])
    return hits[0], bool(grade and re.search(grade, n))


def _material(name: str, article: str, allowed: tuple) -> Finding:
    kind, known = family(name)
    if not kind:
        return _open(article, "material", f"'{name or 'none'}' does not say which alloy it is")
    if kind not in allowed:
        return Finding(article, "material", FAIL, f"{name}, allowed only {' or '.join(allowed)} alloys on the list")
    if known:
        return Finding(article, "material", OK, name)
    return _open(article, "material", f"{name} is {kind}, but the exact grade and process must be checked by hand")


# --- facets -----------------------------------------------------------------------------------

def triangles(cd) -> list:
    """Surface of all solid bodies as triangles in mm; vertices lie on the surface."""
    out = []
    for body in measure.solids(cd):
        for i in range(1, body.Faces.Count + 1):
            _, count, xyz, _, idx = body.Faces.Item(i).CalculateFacets(FACET_CM)
            pts = [tuple(v * 10.0 for v in xyz[k:k + 3]) for k in range(0, len(xyz), 3)]
            out += [tuple(pts[int(idx[3 * t + c]) - 1] for c in range(3)) for t in range(count)]
    if not out:
        raise ModelError("the part has no solid body")
    return out


def _clip(tri, height) -> list:
    """The part of a triangle where height(p) > 0."""
    out = []
    for a, b in zip(tri, tri[1:] + tri[:1]):
        ha, hb = height(a), height(b)
        if ha > 0:
            out.append(a)
        if (ha > 0) != (hb > 0):
            out.append(geom.add(a, geom.mul(geom.sub(b, a), ha / (ha - hb))))
    return out


# --- upright ----------------------------------------------------------------------------------

def _wheel_frame(topo, points: dict, axle: str, turn, offset: float):
    """(origin, YW, ZW) of the wheel coordinate system of C2.1.3, in vehicle axes."""
    c = points[CENTER]
    best = None
    for f in topo.faces:
        if f.type != "cylinder":
            continue
        u = geom.unit(turn(f.axis))
        if abs(u[1]) > math.cos(math.radians(15)) and geom.point_line_distance(c, turn(f.origin), u) <= 1.0:
            if best is None or f.radius > best[0]:
                best = (f.radius, u)
    if best is None:
        return None
    yw = best[1] if best[1][1] < 0 else geom.mul(best[1], -1.0)
    zw = geom.unit(geom.sub((0.0, 0.0, 1.0), geom.mul(yw, yw[2])))
    return geom.add(c, geom.mul(yw, offset)), yw, zw


def _joint(name: str, p, axle: str, origin, yw, zw) -> Finding:
    d = geom.sub(p, origin)
    y, z = geom.dot(d, yw), geom.dot(d, zw)
    where = f"YW {y:.2f}, ZW {z:.2f} mm"
    lowest = JOINT_LOWEST_ZW[axle]
    if y < -EPS and z > lowest + EPS:
        return Finding("C10.3.4 a, b", f"joint {name}", OK, where)
    if name == "rod_out" and y < MEMBER_JOINT_YW - EPS:
        return _open("C10.3.4 d-f", f"joint {name}",
                     f"{where}; allowed only when it is attached to another suspension member, not to the upright")
    return Finding("C10.3.4 a, b", f"joint {name}", FAIL, f"{where}, needed YW below 0 and ZW above {lowest:g}")


def _envelope(tris, turn, origin, yw, spheres) -> Finding:
    art, what = "C10.6.3", "upright outboard of YW=0"

    def height(p):
        return geom.dot(geom.sub(p, origin), yw)

    worst, split = 0.0, False
    for tri in tris:
        poly = _clip(tuple(turn(p) for p in tri), lambda p: height(p) - EPS)
        if not poly:
            continue
        near = [[geom.dist(p, s) <= UPRIGHT_JOINT_SPHERE + EPS for s in spheres] for p in poly]
        if any(all(row[i] for row in near) for i in range(len(spheres))):
            continue
        outside = [height(p) for p, row in zip(poly, near) if not any(row)]
        split = split or not outside
        worst = max([worst, *outside])
    if worst > 0:
        return Finding(art, what, FAIL, f"material reaches {worst:.2f} mm inboard, outside the "
                                        f"{UPRIGHT_JOINT_SPHERE:g} mm sphere around a joint")
    if split:
        return _open(art, what, "material between two joint spheres crosses the plane; look at it by hand")
    return Finding(art, what, OK, f"nothing inboard except inside the joint spheres, measured to {FACET_MM:g} mm; "
                                  "that this material only holds a joint must be judged by hand")


def _upright(app, cd, axle: str, material: str, options: dict) -> list:
    out = [_material(material, "C10.6.4, C15.3.3", ("aluminium", "titanium"))]
    wheel = (("C10.3.4 a, b", "joint positions"), ("C10.6.3", "upright outboard of YW=0"),
             ("C10.10.1", "wheel origin from the car centre"))

    def skip(why):
        return out + [_open(a, w, why) for a, w in wheel] + rest

    rest = [_open("C10.3.4 c", "joints inside the drum", "the drum is an FIA reference surface"),
            _open("C10.1 c", "wheel origin height", "the part does not say where the reference plane Z=0 is"),
            _open("C10.6.2", "loads carried by the upright", "not a dimension")]
    found = hardpoints.collect(app.ActiveDocument, (CENTER, *JOINTS))
    own = {name: p for (a, name), p in found.items() if a == axle}
    if CENTER not in own:
        return skip(f"work point {axle}_{CENTER} is missing")
    offset = options.get("rim_offset")
    if offset is None:
        return skip("say how far the inboard rim plane is from the wheel centre (rim_offset, mm)")
    try:
        turn = hardpoints.FRAMES[hardpoints._frame({(axle, CENTER): own[CENTER]})][1]
    except ModelError as e:
        return skip(str(e))
    own = {k: turn(p) for k, p in own.items()}
    from core.inventor.refs import Topology

    frame = _wheel_frame(Topology(cd), own, axle, turn, float(offset))
    if frame is None:
        return skip(f"no cylindrical bearing seat runs through {axle}_{CENTER}, so the wheel axis is unknown")
    origin, yw, zw = frame
    joints = [(j, _joint(j, own[j], axle, *frame)) for j in JOINTS if j in own]
    out += [f for _, f in joints]
    missing = [f"{axle}_{j}" for j in JOINTS if j not in own]
    if missing:
        out.append(_open("C10.3.4", "other joints", f"no work point {', '.join(missing)}"))
    out.append(_envelope(triangles(cd), turn, origin, yw, [own[j] for j, f in joints if f.status == OK]))
    out.append(_judge("C10.10.1", "wheel origin from the car centre", origin[1], hi=WHEEL_ORIGIN_Y[axle]))
    return out + rest


# --- brake disc -------------------------------------------------------------------------------

def _heights(faces, u) -> list:
    out = [geom.dot(e.center, u) for f in faces for e in f.edges
           if e.radius is not None and geom.parallel(e.axis, u, 0.05)]
    return out + [geom.dot(f.origin, u) for f in faces if f.type == "plane" and geom.parallel(f.normal, u, 0.05)]


def _disc(cd, axle: str) -> list:
    from core.inventor.refs import Topology

    faces = Topology(cd).faces
    rest = [_open("C15.4 c", "friction material", "the material name does not prove a carbon-carbon composite"),
            _open("C11.3.4", "cooling passages that are not round", "only cylindrical holes are measured")]
    outer = [f for f in faces if f.type == "cylinder" and not f.concave]
    if not outer:
        return [_open("C11.3.3", "diameter", "the part has no outer cylinder"),
                _open("C11.3.2", "thickness", "the part has no outer cylinder"), *rest]
    big = max(outer, key=lambda f: f.radius)
    u = geom.unit(big.axis)
    lo, hi = DISC_DIAMETER[axle]
    out = [_judge("C11.3.3", "diameter", big.diameter, lo, hi)]
    rim = _heights([f for f in outer if abs(f.radius - big.radius) < 0.01 and geom.parallel(f.axis, u, 0.05)], u)
    everything = _heights(faces, u)
    at_rim = max(rim) - min(rim) if len(rim) > 1 else None
    total = max(everything) - min(everything) if len(everything) > 1 else None
    if at_rim is not None and at_rim > DISC_THICKNESS + EPS:
        out.append(_judge("C11.3.2", "thickness", at_rim, hi=DISC_THICKNESS))
    elif total is not None and total <= DISC_THICKNESS + EPS:
        out.append(_judge("C11.3.2", "thickness", total, hi=DISC_THICKNESS))
    else:
        size = "cannot be read" if total is None else f"is {total:.2f} mm"
        out.append(_open("C11.3.2", "thickness", f"the whole part along the axis {size}, over the {DISC_THICKNESS:g} mm "
                                                 "allowed for the disc; check the friction ring alone"))
    small = [f for f in faces if f.type == "cylinder" and f.concave]
    holes = [f for f in small if f.edges and all(geom.dist(e.start, e.end) < EPS for e in f.edges)]
    if holes:
        out.append(_judge("C11.3.4", "smallest round hole", min(f.diameter for f in holes), lo=DISC_COOLING_HOLE))
    odd = [f for f in small if f not in holes and f.diameter < DISC_COOLING_HOLE - EPS]
    if odd:
        out.append(_open("C11.3.4", "small rounded surfaces",
                         f"{len(odd)} under {DISC_COOLING_HOLE:g} mm may be a fillet or a cut hole"))
    return out + rest


# --- suspension fairing -----------------------------------------------------------------------

def _hull(points: list) -> list:
    pts = sorted(set((round(x, 6), round(y, 6)) for x, y in points))
    if len(pts) < 3:
        return pts

    def half(seq):
        out: list = []
        for p in seq:
            while len(out) > 1 and ((out[-1][0] - out[-2][0]) * (p[1] - out[-2][1])
                                    - (out[-1][1] - out[-2][1]) * (p[0] - out[-2][0])) <= 0:
                out.pop()
            out.append(p)
        return out[:-1]

    return half(pts) + half(pts[::-1])


def _outside(hull, points) -> float:
    """How far the farthest of the points lies outside a counter-clockwise convex polygon; negative inside."""
    h, p = np.asarray(hull), np.asarray(points)
    e = np.roll(h, -1, axis=0) - h
    normal = np.column_stack((e[:, 1], -e[:, 0])) / np.hypot(e[:, 0], e[:, 1])[:, None]
    return float((p @ normal.T - (h * normal).sum(axis=1)).max())


def section(points: list) -> dict | None:
    """Largest dimension, major axis, thickness and symmetry error of one cross-section, from its outline."""
    hull = _hull(points)
    if len(hull) < 3:
        return None
    area = cx = cy = 0.0
    pairs = list(zip(hull, hull[1:] + hull[:1]))
    for (x0, y0), (x1, y1) in pairs:
        k = x0 * y1 - x1 * y0
        area, cx, cy = area + k / 2, cx + (x0 + x1) * k / 6, cy + (y0 + y1) * k / 6
    if area < 1e-6:
        return None
    cx, cy = cx / area, cy / area
    xx = yy = xy = 0.0
    for (x0, y0), (x1, y1) in pairs:
        x0, y0, x1, y1 = x0 - cx, y0 - cy, x1 - cx, y1 - cy
        k = x0 * y1 - x1 * y0
        xx += (x0 * x0 + x0 * x1 + x1 * x1) * k / 12
        yy += (y0 * y0 + y0 * y1 + y1 * y1) * k / 12
        xy += (x0 * y1 + 2 * x0 * y0 + 2 * x1 * y1 + x1 * y0) * k / 24
    angle = 0.5 * math.atan2(2 * xy, xx - yy)
    axes = []
    for t in (angle, angle + math.pi / 2):
        c, s = math.cos(t), math.sin(t)
        along = [x * c + y * s for x, y in hull]
        across = [-x * s + y * c for x, y in hull]
        mid = -cx * s + cy * c
        flipped = [(a * c - (2 * mid - b) * s, a * s + (2 * mid - b) * c) for a, b in zip(along, across)]
        axes.append((max(along) - min(along), max(across) - min(across), _outside(hull, flipped)))
    symmetric = [a for a in axes if a[2] <= 5 * FACET_MM]
    major, thick, error = max(symmetric) if symmetric else min(axes, key=lambda a: a[2])
    h = np.asarray(hull)
    even = math.hypot(xx - yy, 2 * xy) < 0.02 * (xx + yy)
    return {"even": even, "largest": float(np.sqrt(((h[:, None] - h[None]) ** 2).sum(axis=2).max())), "major": major, "thickness": thick,
            "asymmetry": error, "holds_line": _outside(hull, [(0.0, 0.0)]) <= FACET_MM}


def _cuts(tris, a, b) -> list:
    """(distance from a, section) at even stations along the load line."""
    u, length = geom.unit(geom.sub(b, a)), geom.dist(a, b)
    ex = geom.unit(geom.cross(u, (1.0, 0.0, 0.0) if abs(u[0]) < 0.9 else (0.0, 1.0, 0.0)))
    ey = geom.cross(u, ex)
    p = (np.asarray(tris) - np.asarray(a)) @ np.asarray((u, ex, ey)).T
    start, end = p.reshape(-1, 3), np.roll(p, -1, axis=1).reshape(-1, 3)
    out = []
    for i in range(SECTIONS):
        at = length * (i + 0.5) / SECTIONS + 1e-5
        cross = (start[:, 0] > at) != (end[:, 0] > at)
        s0, s1 = start[cross], end[cross]
        k = (at - s0[:, 0]) / (s1[:, 0] - s0[:, 0])
        pts = (s0[:, 1:] + k[:, None] * (s1[:, 1:] - s0[:, 1:])).tolist()
        s = section(pts)
        if s:
            out.append((at, s))
    return out


SHARED = "; an exception exists only close to a joint shared by two members"


def _worst(article: str, what: str, rows: list, limit: float, error: float, unit: str, exception: str = "") -> Finding:
    at, value = max(rows, key=lambda r: r[1])
    where = f" at {at:.0f} mm along the load line"
    if limit - error < value <= limit + error:
        return _open(article, what, f"{value:.3f}{unit}{where}, too close to {limit:g}{unit} to decide from the mesh")
    f = _judge(article, what, value, hi=limit, unit=unit)
    return Finding(article, what, f.status, f.detail + where + (exception if f.status == FAIL else ""))


def _fairing(app, cd, axle: str) -> list:
    art = "C3.17.3"
    rest = [_open(f"{art} e", "incidence", "needs the car at its Legality Setup"),
            _open("C3.17.1", "internal sealing", "not a dimension"),
            _open("C3.17.6", "surface angle of at most 15 degrees to the load line", "not measured")]
    marks = {}
    for i in range(1, cd.WorkPoints.Count + 1):
        w = cd.WorkPoints.Item(i)
        if str(w.Name).lower() in LOAD_LINE:
            marks[str(w.Name).lower()] = geom.tup(w.Point)
    if len(marks) < 2 or geom.dist(*marks.values()) < 1.0:
        return [_open(art, "cross-section", f"name the two ends of the load line as work points {' and '.join(LOAD_LINE)}"),
                *rest]
    cuts = _cuts(triangles(cd), *(marks[k] for k in LOAD_LINE))
    if not cuts:
        return [_open(art, "cross-section", "the load line does not run through the part"), *rest]
    out = [_worst(f"{art} c i", "largest dimension", [(a, s["largest"]) for a, s in cuts],
                  FAIRING_DIMENSION, 2 * FACET_MM, " mm")]
    skew = [(a, s) for a, s in cuts if s["asymmetry"] > 5 * FACET_MM]
    if skew:
        sure = [r for r in skew if not r[1]["even"]]
        at, s = max(sure or skew, key=lambda r: r[1]["asymmetry"])
        # equal moments give no direction to look for the axis in, so a miss there proves nothing
        out.append(Finding(f"{art} b", "axis of symmetry", FAIL if sure else OPEN,
                           f"none found at {at:.0f} mm along the load line, off by {s['asymmetry']:.2f} mm{SHARED}"))
        out.append(_open(f"{art} c ii, d", "major axis and aspect ratio", "there is no axis of symmetry to measure from"))
    else:
        out.append(Finding(f"{art} b", "axis of symmetry", OK, f"found in the outline of all {len(cuts)} sections"))
        out.append(_worst(f"{art} c ii", "largest dimension over the major axis",
                          [(a, s["largest"] - s["major"]) for a, s in cuts], FAIRING_OVER_MAJOR, 2 * FACET_MM, " mm", SHARED))
        thin = min(s["thickness"] for _, s in cuts)
        out.append(_worst(f"{art} d", "aspect ratio", [(a, s["major"] / s["thickness"]) for a, s in cuts],
                          FAIRING_ASPECT, FAIRING_ASPECT * 2 * FACET_MM / thin, "", SHARED))
    off = [a for a, s in cuts if not s["holds_line"]]
    if not off:
        out.append(Finding(f"{art} a", "load line inside the section", OK, f"in all {len(cuts)} sections"))
    elif axle == "front":
        out.append(_open(f"{art} a", "load line inside the section", f"outside it at {off[0]:.0f} mm; on the front allowed "
                                                                    "only locally, for wheel rim clearance at full lock"))
    else:
        out.append(Finding(f"{art} a", "load line inside the section", FAIL, f"outside it at {off[0]:.0f} mm"))
    if len(cuts) < SECTIONS:
        out.append(_open(art, "rest of the load line", f"only {len(cuts)} of {SECTIONS} sections meet the part"))
    return out + rest


# --- entry ------------------------------------------------------------------------------------

def material_name(doc) -> str:
    try:
        return str(doc.ActiveMaterial.DisplayName)
    except Exception:
        return ""


def check(app, kind: str, options: dict | None = None) -> list[Finding]:
    """Every rule that applies to this kind of part, measured from the open model."""
    if kind not in KINDS:
        raise ModelError(f"F1 part '{kind}' is not known; use {', '.join(KINDS)}")
    doc = app.ActiveDocument
    cd = doc.ComponentDefinition
    if not measure.solids(cd):
        raise ModelError("the part has no solid body")
    axle = "rear" if kind.startswith("rear") else "front"
    if kind.endswith("upright"):
        return _upright(app, cd, axle, material_name(doc), options or {})
    if kind.endswith("brake_disc"):
        return _disc(cd, axle)
    if kind.endswith("fairing"):
        return _fairing(app, cd, axle)
    return [_material(material_name(doc), "C11.2.2, C15.3.7", ("aluminium",)),
            _open("C11.2.3", "at most three attachments", "cannot be told apart from other holes"),
            _open("C11.2.4, C11.2.5", "one to four opposing pairs of round pistons", "cannot be told apart from other bores")]


def describe(kind: str, findings: list[Finding], full: bool = True) -> str:
    bad = [f for f in findings if f.status == FAIL]
    left = [f for f in findings if f.status == OPEN]
    good = [f for f in findings if f.status == OK]
    head = f"F1 rules, {KINDS[kind]}: "
    head += f"{len(bad)} not allowed: " + "; ".join(f.text() for f in bad) if bad else "nothing measured breaks a rule"
    if not full:
        return head + (f". Not checked: {len(left)}" if left else "") + "."
    if good:
        head += ". Within limits: " + "; ".join(f.text() for f in good)
    if left:
        head += ". NOT checked: " + "; ".join(f.text() for f in left)
    return f"{head}. Source: {SOURCE}."

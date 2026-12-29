"""A sculpted body as SAT text, the solid format Inventor reads in one call.

Handing the skin over piece by piece takes hundreds of calls to Inventor. The
same corners, edges and spline faces (core/clay_net.solid) fit in one small file.
"""
from __future__ import annotations

from core import clay_net

HEAD = ("700 0 1 0\n"
        "6 Vortis 20 ASM 228.3.1.65535 NT 24 Thu Jan 01 00:00:00 2026\n"
        "10 9.9999999999999995e-07 1e-10\n")        # one unit is 10 mm; the two tolerances of the format
SIDES = ("0 0 1 0", "1 0 1 1", "1 1 0 1", "0 1 0 0")    # the walk around a patch, in its own u and v


def _num(values) -> str:
    return " ".join(map(repr, values))


def text(s: dict) -> str:
    """The closed body `s` of clay_net.solid, with points in cm."""
    n, edges, faces = s["n"], s["edges"], s["faces"]
    inner = clay_net.knots(n)[4:-4]
    knots = f"0 3 {' '.join(f'{k!r} 1' for k in inner)} 1 3"
    breaks = f"0 0 {len(inner)} {_num(inner)}"
    count = len(inner) + 2
    # Records are numbered in the order they are written; faces come first, a parameter curve names them so.
    f0 = 3
    l0 = f0 + len(faces)
    s0 = l0 + len(faces)
    c0 = s0 + len(faces)
    p0 = c0 + 4 * len(faces)
    e0 = p0 + 4 * len(faces)
    i0 = e0 + len(edges)
    v0 = i0 + len(edges)
    x0 = v0 + len(s["corners"])

    uses: dict = {}
    for f, face in enumerate(faces):
        for side, (at, _) in enumerate(face["loop"]):
            uses.setdefault(at, []).append(c0 + 4 * f + side)
    if any(len(u) != 2 for u in uses.values()) or len(uses) != len(edges):
        raise ValueError("the faces do not close")

    out = ["body $-1 -1 $-1 $1 $-1 $-1",
           "lump $-1 -1 $-1 $-1 $2 $0",
           f"shell $-1 -1 $-1 $-1 $-1 ${f0} $-1 $1"]
    for f in range(len(faces)):
        after = f"${f0 + f + 1}" if f + 1 < len(faces) else "$-1"
        out.append(f"face $-1 -1 $-1 {after} ${l0 + f} $2 $-1 ${s0 + f} forward single")
    for f in range(len(faces)):
        out.append(f"loop $-1 -1 $-1 $-1 ${c0 + 4 * f} ${f0 + f}")
    for face in faces:
        rows = "\n".join(_num(p) for p in face["poles"].reshape(-1, 3).tolist())
        out.append(f"spline-surface $-1 -1 $-1 forward {{ exactsur full nubs 3 3 open open none none {count} {count}\n"
                   f"{knots}\n{knots}\n{rows}\n0\n{breaks}\n{breaks}\nF 1 F 0 F 1 F 0 }} I I I I")
    for f, face in enumerate(faces):
        for side, (at, against) in enumerate(face["loop"]):
            me = c0 + 4 * f + side
            other = next(c for c in uses[at] if c != me)
            out.append(f"coedge $-1 -1 $-1 ${c0 + 4 * f + (side + 1) % 4} ${c0 + 4 * f + (side + 3) % 4} ${other} "
                       f"${e0 + at} {'reversed' if against else 'forward'} ${l0 + f} ${p0 + 4 * f + side}")
    for f, face in enumerate(faces):
        for side, (_, against) in enumerate(face["loop"]):
            out.append(f"pcurve $-1 -1 $-1 0 forward {{ exppc nubs 1 open 2 {'-1 1 0 1' if against else '0 1 1 1'} "
                       f"{SIDES[side]} 0 spline forward {{ ref {f} }} F 0 F 1 F 0 F 1 }} 0 0")
    for i, e in enumerate(edges):
        out.append(f"edge $-1 -1 $-1 ${v0 + e['a']} 0 ${v0 + e['b']} 1 ${uses[i][0]} ${i0 + i} forward @7 unknown")
    for e in edges:
        rows = "\n".join(_num(p) for p in e["poles"].reshape(-1, 3).tolist())
        out.append(f"intcurve-curve $-1 -1 $-1 forward {{ exactcur full nubs 3 open {count}\n{knots}\n{rows}\n"
                   f"0 null_surface null_surface nullbs nullbs I I {breaks} F 1 F 0 }} F 0 F 1")
    first = {}
    for i, e in enumerate(edges):
        first.setdefault(e["a"], i)
        first.setdefault(e["b"], i)
    for v in range(len(s["corners"])):
        out.append(f"vertex $-1 -1 $-1 ${e0 + first[v]} ${x0 + v}")
    for c in s["corners"]:
        out.append(f"point $-1 -1 $-1 {_num([float(v) for v in c])}")
    return HEAD + "".join(f"{r} #\n" for r in out) + "End-of-ACIS-data\n"

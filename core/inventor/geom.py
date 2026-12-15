"""Small vector helpers; points and vectors are plain (x, y, z) tuples in millimetres."""
from __future__ import annotations

import math

SIDES = {"top": (0.0, 0.0, 1.0), "bottom": (0.0, 0.0, -1.0), "right": (1.0, 0.0, 0.0),
         "left": (-1.0, 0.0, 0.0), "back": (0.0, 1.0, 0.0), "front": (0.0, -1.0, 0.0)}
AXES = {"x": (1.0, 0.0, 0.0), "y": (0.0, 1.0, 0.0), "z": (0.0, 0.0, 1.0)}


def tup(p, scale: float = 10.0):
    return (p.X * scale, p.Y * scale, p.Z * scale)


def vec(p, scale: float = 1.0):
    return (p.X * scale, p.Y * scale, p.Z * scale)


def sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def add(a, b):
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def mul(a, k: float):
    return (a[0] * k, a[1] * k, a[2] * k)


def dot(a, b) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a) -> float:
    return math.sqrt(dot(a, a))


def unit(a):
    n = norm(a)
    if n < 1e-12:
        raise ValueError("zero-length vector")
    return (a[0] / n, a[1] / n, a[2] / n)


def dist(a, b) -> float:
    return norm(sub(a, b))


def angle_between(a, b) -> float:
    """Angle in degrees between two vectors."""
    c = dot(a, b) / (norm(a) * norm(b))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def parallel(a, b, tol_deg: float = 0.01) -> bool:
    ang = angle_between(a, b)
    return ang < tol_deg or abs(180.0 - ang) < tol_deg


def along(a, b, tol_deg: float = 1.0) -> bool:
    return angle_between(a, b) < tol_deg


def point_line_distance(p, base, axis) -> float:
    u = unit(axis)
    v = sub(p, base)
    return norm(sub(v, mul(u, dot(v, u))))


def project_on_plane(p, origin, normal):
    n = unit(normal)
    return sub(p, mul(n, dot(sub(p, origin), n)))

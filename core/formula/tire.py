from __future__ import annotations

import math


def magic(x: float, b: float, c: float, d: float, e: float) -> float:
    bx = b * x
    return d * math.sin(c * math.atan(bx - e * (bx - math.atan(bx))))


def mu(t: dict, fz: float, axis: str = "y") -> float:
    return max(0.1, t[f"mu_{axis}"] * (1 - t[f"load_sens_{axis}"] * (fz - t["fz0"]) / t["fz0"]))


def cornering_stiffness(t: dict, fz: float) -> float:
    if fz <= 0:
        return 0.0
    return t["k_y1"] * t["fz0"] * math.sin(2 * math.atan(fz / (t["k_y2"] * t["fz0"])))


def peak_lateral(t: dict, fz: float, lean: float = 0.0) -> float:
    if fz <= 0:
        return 0.0
    return mu(t, fz, "y") * fz * max(0.3, 1 - t["camber_loss"] * (lean - t["camber_opt"]) ** 2)


def lateral(t: dict, alpha: float, fz: float, lean: float = 0.0) -> float:
    if fz <= 0:
        return 0.0
    d = peak_lateral(t, fz, lean)
    b = cornering_stiffness(t, fz) / (t["c_y"] * d)
    return magic(math.radians(alpha + t["camber_shift"] * lean), b, t["c_y"], d, t["e_y"])


def longitudinal(t: dict, kappa: float, fz: float) -> float:
    if fz <= 0:
        return 0.0
    d = mu(t, fz, "x") * fz
    b = t["k_x"] * fz / (t["c_x"] * d)
    return magic(kappa, b, t["c_x"], d, t["e_x"])


def ellipse(t: dict, fx: float, fz: float) -> float:
    if fz <= 0:
        return 0.0
    use = abs(fx) / (mu(t, fz, "x") * fz)
    return math.sqrt(1 - use * use) if use < 1 else 0.0


def combined(t: dict, alpha: float, kappa: float, fz: float, lean: float = 0.0) -> tuple[float, float]:
    if fz <= 0:
        return 0.0, 0.0
    sx, sy = kappa, math.tan(math.radians(alpha))
    s = math.hypot(sx, sy)
    if s < 1e-12:
        return 0.0, lateral(t, 0.0, fz, lean)
    fx = longitudinal(t, math.copysign(s, sx or 1.0), fz)
    fy = lateral(t, math.copysign(math.degrees(math.atan(s)), sy or 1.0), fz, lean)
    return fx * abs(sx) / s, fy * abs(sy) / s


def aligning(t: dict, alpha: float, fz: float, fy: float) -> float:
    if fz <= 0:
        return 0.0
    trail = t["trail0"] / 1000 * fz / t["fz0"] * math.cos(t["trail_c"] * math.atan(t["trail_b"] * math.radians(alpha)))
    return -trail * fy


def peak_slip(t: dict, fz: float) -> float:
    best = max(range(0, 251), key=lambda i: lateral(t, i / 10, fz))
    return best / 10

from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.optimize import brentq, root

from core.formula import kinematics, steering, tire
from core.formula.kinematics import GeometryError

G = 9.81
RHO = 1.225


@dataclass
class Solution:
    ok: bool
    ay: float
    speed: float
    beta: float = 0.0
    steer: float = 0.0
    drive: float = 0.0
    roll: float = 0.0
    loads: tuple = ()
    slips: tuple = ()
    lateral: tuple = ()
    leans: tuple = ()
    front_use: float = 0.0
    rear_use: float = 0.0
    extra: dict = field(default_factory=dict)

    @property
    def balance(self) -> float:
        return self.front_use - self.rear_use


class Car:
    def __init__(self, setup: dict):
        v = setup["vehicle"]
        self.setup, self.t = setup, setup["tire"]
        self.m = v["mass"]
        self.L = v["wheelbase"] / 1000
        self.b = v["front_weight"] * self.L
        self.a = self.L - self.b
        self.h = v["cg_height"] / 1000
        self.iz = v["yaw_inertia"]
        self.corners = [kinematics.corner(setup, a) for a in ("front", "rear")]
        static = [c.static() for c in self.corners]
        self.track = [2 * s["half_track"] / 1000 for s in static]
        self.hrc = [s["roll_center"] / 1000 for s in static]
        self.mr = [s["motion_ratio"] for s in static]
        kt = v["tire_stiffness"]
        self.wheel_rate = [k * r * r for k, r in zip((v["spring_front"], v["spring_rear"]), self.mr)]
        ride = [w * kt / (w + kt) * 1000 for w in self.wheel_rate]
        self.kroll = [k * t * t / 2 + math.degrees(arb)
                      for k, t, arb in zip(ride, self.track, (v["arb_front"], v["arb_rear"]))]
        self.ack = steering.effective_ackermann(setup)
        self.curves = [self._curve(c) for c in self.corners]
        self.area_l, self.area_d, self.aero_f = v["cl_a"], v["cd_a"], v["aero_front"]
        self.drive_split = {"rear": (0.0, 1.0), "front": (1.0, 0.0), "all": (0.5, 0.5)}[v["drive"]]

    @staticmethod
    def _curve(c):
        z, cam, toe = [], [], []
        for q in np.linspace(-25, 25, 11):
            try:
                s = c.solve(float(q))
            except GeometryError:
                continue
            z.append(q)
            cam.append(s.camber)
            toe.append(s.toe)
        return np.polyfit(z, cam, 2).tolist(), np.polyfit(z, toe, 2).tolist()

    def downforce(self, speed: float) -> float:
        return 0.5 * RHO * self.area_l * speed * speed

    def drag(self, speed: float) -> float:
        return 0.5 * RHO * self.area_d * speed * speed

    def roll_angle(self, ay: float) -> float:
        hra = (self.hrc[0] * self.b + self.hrc[1] * self.a) / self.L
        arm = self.h - hra
        return self.m * ay * arm / max(1.0, sum(self.kroll) - self.m * G * arm)

    def transfer(self, ay: float) -> tuple[float, float]:
        roll = self.roll_angle(ay)
        mf = (self.m * self.b / self.L, self.m * self.a / self.L)
        return tuple((self.kroll[i] * roll + mf[i] * ay * self.hrc[i]) / self.track[i] for i in (0, 1))

    def loads(self, ay: float, speed: float = 0.0, ax: float = 0.0) -> tuple:
        df = self.downforce(speed)
        pitch = self.m * ax * self.h / self.L
        front = self.m * G * self.b / self.L + df * self.aero_f - pitch
        rear = self.m * G * self.a / self.L + df * (1 - self.aero_f) + pitch
        out = []
        for total, dz in zip((front, rear), self.transfer(ay)):
            total = max(0.0, total)
            dz = max(-total / 2, min(total / 2, dz))
            out += [total / 2 - dz, total / 2 + dz]
        return tuple(out)

    def attitude(self, ay: float) -> list[tuple[float, float]]:
        roll = self.roll_angle(ay)
        deg = math.degrees(roll)
        out = []
        for i in (0, 1):
            z = max(-25.0, min(25.0, math.tan(roll) * self.track[i] * 500))
            cam, toe = self.curves[i]
            out.append((np.polyval(cam, -z) - deg, -np.polyval(toe, -z)))
            out.append((-(np.polyval(cam, z) + deg), np.polyval(toe, z)))
        return [(float(a), float(b)) for a, b in out]

    def wheel_steer(self, steer: float) -> tuple[float, float]:
        inner, outer = steering.split(steer, self.ack, self.L * 1000, self.track[0] * 1000)
        return (inner, outer) if steer >= 0 else (-outer, -inner)

    def forces(self, vx: float, vy: float, r: float, steer: float, drive: float, loads: tuple, attitude: list):
        dl, dr = self.wheel_steer(steer)
        spots = ((self.a, self.track[0] / 2, dl), (self.a, -self.track[0] / 2, dr),
                 (-self.b, self.track[1] / 2, 0.0), (-self.b, -self.track[1] / 2, 0.0))
        fx_t = fy_t = mz = 0.0
        slips, lats = [], []
        for i, (x, y, d) in enumerate(spots):
            lean, toe = attitude[i]
            angle = d + toe
            slip = angle - math.degrees(math.atan2(vy + r * x, max(0.5, vx - r * y)))
            fx = drive * self.drive_split[i // 2] / 2
            fy = tire.lateral(self.t, slip, loads[i], lean) * tire.ellipse(self.t, fx, loads[i])
            c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            bx, by = fx * c - fy * s, fx * s + fy * c
            fx_t += bx
            fy_t += by
            mz += x * by - y * bx
            slips.append(slip)
            lats.append(fy)
        return fx_t, fy_t, mz, slips, lats

    def capacity(self, loads: tuple, leans, drive: float = 0.0) -> tuple[float, float]:
        out = []
        for axle in (0, 1):
            fx = drive * self.drive_split[axle] / 2
            out.append(sum(tire.peak_lateral(self.t, loads[i], leans[i]) * tire.ellipse(self.t, fx, loads[i])
                           for i in (2 * axle, 2 * axle + 1)))
        return out[0], out[1]

    def steady(self, ay: float, speed: float, ax: float = 0.0, guess=None) -> Solution:
        r = ay / speed
        loads = self.loads(ay, speed, ax)
        att = self.attitude(ay)
        w = self.m * G
        drag = self.drag(speed)

        def residual(q):
            beta, steer, drive = q[0], q[1], q[2] * w
            sb, cb = math.sin(math.radians(beta)), math.cos(math.radians(beta))
            fx, fy, mz, _, _ = self.forces(speed * cb, speed * sb, r, steer, drive, loads, att)
            return [(fy - self.m * (ay * cb + ax * sb)) / w,
                    (fx - drag - self.m * (ax * cb - ay * sb)) / w, mz / (w * self.L)]

        start = guess if guess is not None else [0.0, math.degrees(self.L * r / speed) + 1.0, (drag + self.m * ax) / w]
        res = root(residual, start, method="hybr", tol=1e-9)
        ok = bool(max(abs(v) for v in residual(res.x)) < 1e-6 and abs(res.x[1]) < 45 and abs(res.x[0]) < 25)
        if not ok:
            return Solution(False, ay, speed)
        beta, steer, drive = float(res.x[0]), float(res.x[1]), float(res.x[2]) * w
        _, _, _, slips, lats = self.forces(speed * math.cos(math.radians(beta)), speed * math.sin(math.radians(beta)),
                                           r, steer, drive, loads, att)
        leans = tuple(a for a, _ in att)
        cf, cr = self.capacity(loads, leans, drive)
        return Solution(True, ay, speed, beta, steer, drive, math.degrees(self.roll_angle(ay)), loads, tuple(slips),
                        tuple(lats), leans, (lats[0] + lats[1]) / cf if cf else 9.0,
                        (lats[2] + lats[3]) / cr if cr else 9.0, {"raw": res.x})

    def limit(self, radius: float = 0.0, speed: float = 0.0, ax: float = 0.0) -> Solution:
        def at(ay, guess):
            return self.steady(ay, speed or math.sqrt(ay * radius), ax, guess)

        best, step, ay = None, 1.0, 1.0
        for first in (1.0, 2.0, 4.0, 0.5, 6.0, 8.0):
            v = speed or math.sqrt(first * radius)
            turn = math.degrees(self.L * first / v ** 2)
            for lead in (1.0, 0.0, 3.0, -1.0):
                best = self.steady(first, v, ax, [0.0, turn + lead, (self.drag(v) + self.m * ax) / (self.m * G)])
                if best.ok:
                    break
            if best.ok:
                break
        if not best.ok:
            raise GeometryError("the car finds no steady state in this corner")
        ay = best.ay + step
        while step > 0.005 and ay < 60:
            sol = at(ay, best.extra["raw"])
            if sol.ok:
                best = sol
                ay += step
            else:
                step /= 2
                ay = best.ay + step
        return best

    def axle_stiffness(self, speed: float = 0.0) -> tuple[float, float]:
        loads = self.loads(0.0, speed)
        c = [tire.cornering_stiffness(self.t, f) for f in loads]
        return c[0] + c[1], c[2] + c[3]

    def understeer_gradient(self, radius: float = 100.0, lo: float = 0.1, hi: float = 0.3) -> float:
        a = self.steady(lo * G, math.sqrt(lo * G * radius))
        b = self.steady(hi * G, math.sqrt(hi * G * radius), guess=a.extra.get("raw"))
        if not (a.ok and b.ok):
            raise GeometryError("the car cannot hold this corner")
        return (b.steer - a.steer) / (hi - lo)

    def bicycle_gradient(self) -> float:
        cf, cr = self.axle_stiffness()
        return math.degrees(self.m * G / self.L * (self.b / cf - self.a / cr))


class Bicycle:
    def __init__(self, m, iz, a, b, cf, cr, speed):
        self.m, self.iz, self.a, self.b, self.cf, self.cr, self.v = m, iz, a, b, cf, cr, speed
        self.A = np.array([[-(cf + cr) / (m * speed), (b * cr - a * cf) / (m * speed ** 2) - 1],
                           [(b * cr - a * cf) / iz, -(a * a * cf + b * b * cr) / (iz * speed)]])
        self.B = np.array([cf / (m * speed), a * cf / iz])

    @classmethod
    def of(cls, car: Car, speed: float) -> "Bicycle":
        cf, cr = car.axle_stiffness(speed)
        return cls(car.m, car.iz, car.a, car.b, cf, cr, speed)

    def yaw_gain(self) -> float:
        return float(np.linalg.solve(-self.A, self.B)[1])

    def stable(self) -> bool:
        return bool(np.all(np.linalg.eigvals(self.A).real < 0))

    def damping(self) -> tuple[float, float]:
        wn = math.sqrt(max(0.0, float(np.linalg.det(self.A))))
        return wn, float(-np.trace(self.A) / (2 * wn)) if wn else 0.0

    def response(self, hz) -> tuple[np.ndarray, np.ndarray]:
        gain, phase = [], []
        for f in np.atleast_1d(hz):
            x = np.linalg.solve(2j * math.pi * f * np.eye(2) - self.A, self.B.astype(complex))
            gain.append(abs(x[1]))
            phase.append(math.degrees(np.angle(x[1])))
        return np.array(gain), np.array(phase)

    def bandwidth(self) -> float:
        g0 = self.yaw_gain()
        for f in np.linspace(0.1, 15, 300):
            if self.response(f)[0][0] < g0 / math.sqrt(2):
                return float(f)
        return 15.0


def step_steer(car: Car, speed: float = 15.0, steer: float = 2.0, seconds: float = 1.5, ramp: float = 0.05,
               dt: float = 0.004) -> dict:
    def deriv(x, t):
        vy, r, ayf = x
        d = steer * min(1.0, t / ramp) if ramp else steer
        loads, att = car.loads(abs(ayf), speed), car.attitude(abs(ayf))
        _, fy, mz, _, _ = car.forces(speed, vy, r, d, 0.0, loads, att)
        ay = fy / car.m
        return np.array([ay - speed * r, mz / car.iz, (ay - ayf) / 0.06]), ay

    x, out = np.zeros(3), {"t": [], "yaw": [], "ay": [], "beta": []}
    for i in range(int(seconds / dt) + 1):
        t = i * dt
        k1, ay = deriv(x, t)
        out["t"].append(round(t, 4))
        out["yaw"].append(math.degrees(x[1]))
        out["ay"].append(ay / G)
        out["beta"].append(math.degrees(math.atan2(x[0], speed)))
        k2, _ = deriv(x + dt / 2 * k1, t + dt / 2)
        k3, _ = deriv(x + dt / 2 * k2, t + dt / 2)
        k4, _ = deriv(x + dt * k3, t + dt)
        x = x + dt / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
    final = out["yaw"][-1]
    out["final_yaw"] = final
    out["overshoot"] = 100 * (max(out["yaw"]) / final - 1) if final > 0 else 0.0
    out["rise"] = next((t for t, y in zip(out["t"], out["yaw"]) if y >= 0.9 * final), seconds)
    return out


def skidpad(car: Car, radius: float = 9.125) -> dict:
    s = car.limit(radius=radius)
    return {"radius": radius, "time": 2 * math.pi * radius / s.speed, "speed": s.speed, "ay": s.ay / G,
            "steer": s.steer, "beta": s.beta, "roll": s.roll, "balance": s.balance, "solution": s}


def slalom(car: Car, spacing: float = 10.0, amplitude: float = 0.9) -> dict:
    def margin(speed):
        w = math.pi * speed / spacing
        ay = amplitude * w * w
        yaw = ay / speed * w * car.iz / car.L
        loads = car.loads(ay, speed)
        cf, cr = car.capacity(loads, [a for a, _ in car.attitude(ay)])
        need_f = math.hypot(car.m * car.b / car.L * ay, yaw)
        need_r = math.hypot(car.m * car.a / car.L * ay, yaw)
        return min(cf / need_f, cr / need_r) - 1, "front" if cf / need_f < cr / need_r else "rear"

    v = brentq(lambda q: margin(q)[0], 2.0, 60.0)
    return {"speed": v, "spacing": spacing, "ay": amplitude * (math.pi * v / spacing) ** 2 / G, "limited": margin(v)[1]}

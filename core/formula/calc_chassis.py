from __future__ import annotations

import json
import math
from dataclasses import replace
from functools import lru_cache

from core.formula import kinematics
from core.formula.calc_base import Calc, I, O, geometry_origin
from core.formula.vehicle import Car, G

RCVD = "Milliken & Milliken, Race Car Vehicle Dynamics (RCVD), poglavlje o ovešenju i ponašanju vozila u krivini"
GILL = "Gillespie, Fundamentals of Vehicle Dynamics, poglavlje o vožnji (ride) i o valjanju"
DEG = 180 / math.pi


@lru_cache(maxsize=8)
def _car_blob(blob: str) -> Car:
    return Car(json.loads(blob))


def car_of(setup: dict) -> Car:
    return _car_blob(json.dumps(setup, sort_keys=True, default=float))


@lru_cache(maxsize=8)
def _statics_blob(blob: str):
    s = json.loads(blob)
    return tuple(kinematics.corner(s, a).static() for a in ("front", "rear"))


def statics(setup: dict):
    return _statics_blob(json.dumps(setup, sort_keys=True, default=float))


def derived(setup: dict) -> dict:
    sf, sr = statics(setup)
    gf, gr = geometry_origin(setup, "front"), geometry_origin(setup, "rear")
    return {"mr_f": (sf["motion_ratio"], gf), "mr_r": (sr["motion_ratio"], gr),
            "track_f": (2 * sf["half_track"] / 1000, gf), "track_r": (2 * sr["half_track"] / 1000, gr),
            "hrc_f": (sf["roll_center"], gf), "hrc_r": (sr["roll_center"], gr)}


def ride_rate(ks: float, mr: float, kt: float) -> tuple[float, float]:
    kw = ks * mr * mr
    return kw, kw * kt / (kw + kt)


def ride_freq(kr: float, ms: float) -> float:
    return math.sqrt(kr * 1000 / ms) / (2 * math.pi)


def spring_for_freq(f: float, ms: float, kt: float, mr: float) -> float:
    kr = (2 * math.pi * f) ** 2 * ms / 1000
    if kr >= kt:
        raise ValueError("ciljna frekvencija je nedostižna jer je guma mekša od tražene vozne krutosti")
    return kr * kt / (kt - kr) / (mr * mr)


def sprung(m: float, fw: float, mu: float, front: bool) -> float:
    ms = m * (fw if front else 1 - fw) / 2 - mu
    if ms <= 0:
        raise ValueError("neoslonjena masa je veća od mase koja pada na točak")
    return ms


def crit_damping(kr: float, ms: float) -> float:
    return 2 * math.sqrt(kr * 1000 * ms)


def kphi_spring(kr: float, track: float) -> float:
    return kr * 1000 * track * track / 2


def kphi_arb(arb_per_deg: float) -> float:
    return arb_per_deg * DEG


def roll_gradient(m: float, h: float, hra: float, ksum: float) -> float:
    arm = h - hra
    den = ksum - m * G * arm
    if den <= 0:
        raise ValueError("ukupna krutost valjanja ne drži težište, model valjanja nije stabilan")
    return math.degrees(m * arm / den * G)


def arb_for_share(share: float, k_other: float, kphi_s: float) -> float:
    return (share / (1 - share) * k_other - kphi_s) / DEG


def _corner(v: dict, axle: str) -> dict:
    f = axle == "f"
    ms = sprung(v["mass"], v["fw"], v["mu_" + axle], f)
    kw, kr = ride_rate(v["ks_" + axle], v["mr_" + axle], v["kt"])
    return {"ms": ms, "kw": kw, "kr": kr, "f": ride_freq(kr, ms)}


def roll_model(v: dict, ay: float) -> dict:
    m, fw = v["mass"], v["fw"]
    out = {}
    for a in "fr":
        _, kr = ride_rate(v["ks_" + a], v["mr_" + a], v["kt"])
        out["ks_" + a] = kphi_spring(kr, v["track_" + a])
        out["ka_" + a] = kphi_arb(v["arb_" + a])
        out["k_" + a] = out["ks_" + a] + out["ka_" + a]
    hrf, hrr = v["hrc_f"] / 1000, v["hrc_r"] / 1000
    hra = fw * hrf + (1 - fw) * hrr
    arm = v["h"] / 1000 - hra
    ksum = out["k_f"] + out["k_r"]
    den = ksum - m * G * arm
    if den <= 0:
        raise ValueError("ukupna krutost valjanja ne drži težište, model valjanja nije stabilan")
    phi = m * ay * arm / den
    out.update(phi=phi, arm=arm, hra=hra, ksum=ksum, share=out["k_f"] / ksum)
    for a, mass, hrc in (("f", m * fw, hrf), ("r", m * (1 - fw), hrr)):
        out["geo_" + a] = mass * ay * hrc / v["track_" + a]
        out["el_" + a] = out["k_" + a] * phi / v["track_" + a]
        out["dfz_" + a] = out["geo_" + a] + out["el_" + a]
    return out


def _spring_inputs() -> list:
    return [
        I("ks_f", "Opruga napred", "N/mm", 1e-3, 1000, (15, 80), path=("vehicle", "spring_front"),
          info="Krutost opruge: koliko njutna treba da se opruga skrati za jedan milimetar."),
        I("ks_r", "Opruga pozadi", "N/mm", 1e-3, 1000, (15, 80), path=("vehicle", "spring_rear"),
          info="Krutost zadnje opruge u N/mm, merena na samoj opruzi."),
        I("mr_f", "Motion ratio napred", "", 0.05, 3.0, (0.6, 1.3), ask=False, derived=True,
          info="Odnos hoda opruge i hoda točka, izračunat iz geometrije."),
        I("mr_r", "Motion ratio pozadi", "", 0.05, 3.0, (0.6, 1.3), ask=False, derived=True,
          info="Odnos hoda opruge i hoda točka, izračunat iz geometrije."),
        I("kt", "Vertikalna krutost gume", "N/mm", 1, 2000, (50, 200), path=("vehicle", "tire_stiffness"),
          info="Koliko se guma sabija pod opterećenjem; guma je takođe opruga, u nizu sa oprugom ovešenja."),
        I("mass", "Masa vozila sa vozačem", "kg", 50, 2000, (200, 400), path=("vehicle", "mass"),
          info="Ukupna masa spremnog bolida sa vozačem."),
        I("fw", "Udeo težine napred", "", 0.2, 0.8, (0.4, 0.55), ask=False, path=("vehicle", "front_weight"),
          info="Koji deo težine nose prednji točkovi, od 0 do 1."),
        I("mu_f", "Neoslonjena masa po točku napred", "kg", 0.5, 80, (6, 16),
          info="Masa koja se kreće sa točkom, a ne nosi je opruga: točak, guma, rukavac i deo ramena."),
        I("mu_r", "Neoslonjena masa po točku pozadi", "kg", 0.5, 80, (6, 16),
          info="Masa koja se kreće sa zadnjim točkom, a ne nosi je opruga."),
    ]


def _free(setup: dict) -> dict:
    return {**derived(setup), "mu_f": (10.0, "pretpostavka"), "mu_r": (10.0, "pretpostavka")}


def quiet(inputs: list, *keys) -> list:
    return [replace(i, ask=False) if i.key in keys else i for i in inputs]


def _say_springs(v: dict, o: dict) -> str:
    text = (f"Frekvencija ovešenja je {o['f_f']:.2f} Hz napred i {o['f_r']:.2f} Hz pozadi, odnos zadnja prema prednjoj "
            f"{o['f_ratio']:.2f}. Neoslonjena masa po točku je pretpostavka od {v['mu_f']:g} kg.")
    for a, name in (("f", "napred"), ("r", "pozadi")):
        if o.get("ks_need_" + a) is not None:
            text += f" Za {v['tf_' + a]:g} Hz {name} treba opruga od {o['ks_need_' + a]:.1f} N/mm."
    return text


def _springs(v: dict, _setup: dict) -> dict:
    out = {}
    for a in "fr":
        c = _corner(v, a)
        out.update({"ms_" + a: c["ms"], "kw_" + a: c["kw"], "kr_" + a: c["kr"], "f_" + a: c["f"]})
        if v.get("tf_" + a) is not None:
            out["ks_need_" + a] = spring_for_freq(v["tf_" + a], c["ms"], v["kt"], v["mr_" + a])
    out["f_ratio"] = out["f_r"] / out["f_f"]
    return out


def _springs_analytic(setup, v, out):
    rigid = ride_rate(50, 1.0, 1e9)[1]
    half = ride_rate(50, 0.8, 32)[1]
    kr = ride_rate(40, 0.8, 100)[1]
    return [("Kt→∞, Ks=50 N/mm, MR=1, ms=50 kg: f = √(50000/50)/(2π) = 5.0329 Hz", ride_freq(rigid, 50), 5.0329, 1e-4),
            ("Ks=50, MR=0.8, Kt=Kw=32 N/mm: Kr = 16 N/mm", half, 16.0, 1e-9),
            ("isti slučaj, ms=50 kg: f = √(16000/50)/(2π) = 2.8470 Hz", ride_freq(half, 50), 2.8470, 1e-4),
            ("Ks=40, MR=0.8, Kt=100: Kw = 25.6, Kr = 25.6·100/125.6 = 20.382 N/mm", kr, 20.3822, 1e-5)]


def _springs_check(v, out, setup):
    checks = []
    for a in "fr":
        checks.append((f"Kr {a} je manje od Kw i od Kt (opruge u nizu)", out["kr_" + a] < min(out["kw_" + a], v["kt"])))
        delta = out["ms_" + a] * G / (out["kr_" + a] * 1000)
        alt = math.sqrt(G / delta) / (2 * math.pi)
        checks.append((f"frekvencija {a} se slaže sa računom preko statičkog ugiba", math.isclose(alt, out["f_" + a], rel_tol=1e-9)))
        if "ks_need_" + a in out:
            back = ride_freq(ride_rate(out["ks_need_" + a], v["mr_" + a], v["kt"])[1], out["ms_" + a])
            checks.append((f"obrnut račun ({a}) vraća ciljnu frekvenciju", math.isclose(back, v["tf_" + a], rel_tol=1e-9)))
    return checks


SPRINGS = Calc(
    "opruge", "Opruge i frekvencija ovešenja",
    "Kw = Ks · MR²;  Kr = Kw · Kt / (Kw + Kt);  f = √(Kr / ms) / (2π);  obrnuto: Kr = (2π·f)² · ms",
    f"{RCVD}; {GILL}",
    "Frekvencija ovešenja je koliko puta u sekundi se karoserija njiše gore-dole na oprugama kada je gurneš, kao klatno. "
    "Opruga i guma su dve opruge u nizu, zato je rezultat mekši od opruge same.",
    "Određuje koliko ovešenje prati neravnine i koliko se auto ljulja pri kočenju i ubrzanju. Zadnja frekvencija malo viša "
    "od prednje je uobičajena preporuka za miran hod (iskustveno pravilo).",
    "Tvrđe ovešenje: manje valjanja i nagibanja, brži odziv, ali guma slabije prati neravnine i lakše gubi kontakt sa podlogom.",
    "Mekše ovešenje: bolji kontakt na neravninama, ali više valjanja i veći hod, a ovešenje može da udari u graničnike.",
    _spring_inputs() + [I("tf_f", "Ciljna frekvencija napred", "Hz", 0.3, 15, (2, 4), optional=True,
                          info="Ako želiš da saznaš koja opruga daje određenu frekvenciju, zadaj je ovde, inače preskoči."),
                        I("tf_r", "Ciljna frekvencija pozadi", "Hz", 0.3, 15, (2, 4), optional=True,
                          info="Ciljna frekvencija zadnjeg ovešenja, ili preskoči.")],
    [O("ms_f", "Oslonjena masa napred", "kg", sane=(1, 1000), card=False), O("ms_r", "Oslonjena masa pozadi", "kg", sane=(1, 1000), card=False),
     O("kw_f", "Wheel rate napred", "N/mm", sane=(0.01, 2000), card=False), O("kw_r", "Wheel rate pozadi", "N/mm", sane=(0.01, 2000), card=False),
     O("kr_f", "Ride rate napred", "N/mm", sane=(0.01, 2000), card=False), O("kr_r", "Ride rate pozadi", "N/mm", sane=(0.01, 2000), card=False),
     O("f_f", "Frekvencija napred", "Hz", sane=(0.3, 15), limit="ride_frequency"),
     O("f_r", "Frekvencija pozadi", "Hz", sane=(0.3, 15), limit="ride_frequency"),
     O("f_ratio", "Odnos zadnja/prednja", "", sane=(0.3, 3), limit="ride_frequency_ratio"),
     O("ks_need_f", "Potrebna opruga napred", "N/mm", sane=(0.01, 1000)), O("ks_need_r", "Potrebna opruga pozadi", "N/mm", sane=(0.01, 1000))],
    _springs, _springs_analytic, _free, _springs_check, _say_springs)


def _damp(v: dict, setup: dict) -> dict:
    out = {}
    for a in "fr":
        c = _corner(v, a)
        cc = crit_damping(c["kr"], c["ms"])
        cw = v["zeta_" + a] * cc
        out.update({"c_crit_" + a: cc, "c_wheel_" + a: cw, "c_damp_" + a: cw / v["mr_" + a] ** 2})
        if v.get("c_" + a) is not None:
            out["zeta_now_" + a] = v["c_" + a] * v["mr_" + a] ** 2 / cc
    return out


def _damp_analytic(setup, v, out):
    cc = crit_damping(20, 50)
    return [("K=20 N/mm, m=50 kg: c_crit = 2·√(20000·50) = 2000 N·s/m", cc, 2000.0, 1e-9),
            ("ζ=0.65: c_kotač = 1300 N·s/m", 0.65 * cc, 1300.0, 1e-9),
            ("MR=0.8: c_amortizer = 1300/0.64 = 2031.25 N·s/m", 0.65 * cc / 0.8 ** 2, 2031.25, 1e-9),
            ("obrnuto: ζ = 2031.25·0.64/2000 = 0.65", 2031.25 * 0.8 ** 2 / cc, 0.65, 1e-9)]


def _damp_check(v, out, setup):
    checks = []
    for a in "fr":
        back = out["c_damp_" + a] * v["mr_" + a] ** 2 / out["c_crit_" + a]
        checks.append((f"obrnut račun ({a}) vraća zadati ζ", math.isclose(back, v["zeta_" + a], rel_tol=1e-9)))
    return checks


def _say_damp(v, o):
    text = (f"Za ζ {v['zeta_f']:g} napred amortizer treba oko {o['c_damp_f']:.0f} N·s/m, a za ζ {v['zeta_r']:g} pozadi "
            f"{o['c_damp_r']:.0f} N·s/m, mereno na samom amortizeru.")
    for a, n in (("f", "napred"), ("r", "pozadi")):
        if o.get("zeta_now_" + a) is not None:
            text += f" Postojeći amortizer {n} daje ζ {o['zeta_now_' + a]:.2f}."
    return text


DAMPERS = Calc(
    "amortizeri", "Amortizeri i prigušenje",
    "c_krit = 2·√(Kr · ms);  c_točak = ζ · c_krit;  c_amortizer = c_točak / MR²;  obrnuto: ζ = c_amortizer · MR² / c_krit",
    f"{RCVD}; {GILL}",
    "Prigušenje je koliko amortizer koči njihanje. Odnos ζ (zeta) kaže koliko je to blizu kritičnog prigušenja, kada bi se "
    "karoserija posle udarca vratila bez ijednog njihaja: ζ = 1 je kritično, ispod toga se još malo njiše.",
    "Bez prigušenja bi se auto njihao posle svake neravnine. Previše prigušenja ga čini tvrdim i guma gubi kontakt na neravninama.",
    "Veće ζ: karoserija se brže smiruje i odziv je oštriji, ali ovešenje je tvrđe i prenosi udare.",
    "Manje ζ: mekši i udobniji hod, ali se karoserija duže njiše i vozilo deluje nesigurno.",
    quiet(_spring_inputs(), "ks_f", "ks_r", "kt", "mass", "mu_f", "mu_r") + [
        I("zeta_f", "Ciljno prigušenje napred (ζ)", "", 0.05, 3.0, (0.5, 0.8),
          info="Odnos prigušenja: 0.65 je razuman početak."),
        I("zeta_r", "Ciljno prigušenje pozadi (ζ)", "", 0.05, 3.0, (0.5, 0.8), info="Odnos prigušenja pozadi."),
        I("c_f", "Postojeći amortizer napred", "N·s/m", 1, 20000, (300, 4000), optional=True,
          info="Ako već imaš amortizer, unesi njegovo prigušenje na samom amortizeru, inače preskoči."),
        I("c_r", "Postojeći amortizer pozadi", "N·s/m", 1, 20000, (300, 4000), optional=True,
          info="Prigušenje postojećeg zadnjeg amortizera, ili preskoči.")],
    [O("c_crit_f", "Kritično prigušenje napred (na točku)", "N·s/m", sane=(1, 1e5), card=False),
     O("c_crit_r", "Kritično prigušenje pozadi (na točku)", "N·s/m", sane=(1, 1e5), card=False),
     O("c_wheel_f", "Prigušenje na točku napred", "N·s/m", sane=(1, 1e5), card=False),
     O("c_wheel_r", "Prigušenje na točku pozadi", "N·s/m", sane=(1, 1e5), card=False),
     O("c_damp_f", "Potreban amortizer napred", "N·s/m", sane=(1, 2e5)),
     O("c_damp_r", "Potreban amortizer pozadi", "N·s/m", sane=(1, 2e5)),
     O("zeta_now_f", "ζ postojećeg amortizera napred", "", sane=(0.01, 5), limit="damping_ratio"),
     O("zeta_now_r", "ζ postojećeg amortizera pozadi", "", sane=(0.01, 5), limit="damping_ratio")],
    _damp, _damp_analytic, lambda s: {**_free(s), "zeta_f": (0.65, "pretpostavka"), "zeta_r": (0.65, "pretpostavka")},
    _damp_check, _say_damp)

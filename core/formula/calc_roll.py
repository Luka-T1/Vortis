from __future__ import annotations

import math

from core.formula.calc_base import Calc, I, O
from core.formula.calc_chassis import (DEG, RCVD, GILL, _free, _spring_inputs, arb_for_share, car_of, kphi_arb, kphi_spring,
                                       quiet, ride_rate, roll_gradient, roll_model)
from core.formula.vehicle import G

ROLL_INPUTS = quiet(_spring_inputs(), "ks_f", "ks_r", "kt", "mass", "mu_f", "mu_r") + [
    I("arb_f", "Stabilizator napred", "N·m/deg", 0, 5000, (0, 600), path=("vehicle", "arb_front"),
      info="Krutost prednjeg stabilizatora: moment koji se opire valjanju za jedan stepen."),
    I("arb_r", "Stabilizator pozadi", "N·m/deg", 0, 5000, (0, 600), path=("vehicle", "arb_rear"),
      info="Krutost zadnjeg stabilizatora u N·m po stepenu valjanja."),
    I("h", "Visina težišta", "mm", 50, 1000, (250, 350), ask=False, path=("vehicle", "cg_height"),
      info="Koliko je težište iznad tla."),
    I("track_f", "Širina traga napred", "m", 0.4, 2.5, (1.0, 1.4), ask=False, derived=True, info="Razmak točkova napred."),
    I("track_r", "Širina traga pozadi", "m", 0.4, 2.5, (1.0, 1.4), ask=False, derived=True, info="Razmak točkova pozadi."),
    I("hrc_f", "Visina centra valjanja napred", "mm", -300, 600, (0, 100), ask=False, derived=True,
      info="Tačka oko koje se prednja osovina vrti pri valjanju."),
    I("hrc_r", "Visina centra valjanja pozadi", "mm", -300, 600, (0, 100), ask=False, derived=True,
      info="Tačka oko koje se zadnja osovina vrti pri valjanju."),
]


def _roll(v: dict, setup: dict) -> dict:
    r = roll_model(v, G)
    out = {"ks_f": r["ks_f"], "ks_r": r["ks_r"], "ka_f": r["ka_f"], "ka_r": r["ka_r"], "k_f": r["k_f"], "k_r": r["k_r"],
           "share": r["share"], "grad": math.degrees(r["phi"]), "dfz_f": r["dfz_f"], "dfz_r": r["dfz_r"],
           "tshare": r["dfz_f"] / (r["dfz_f"] + r["dfz_r"])}
    out["tshare_err"] = abs(out["tshare"] - (v["fw"] + 0.04))
    notes = []
    if v.get("target_share") is not None:
        s = v["target_share"]
        need = arb_for_share(s, r["k_r"], r["ks_f"])
        if need < 0:
            notes.append("Opruge same već daju veći udeo napred od cilja: prednji stabilizator ne može da ga smanji, "
                         "smanji prednju oprugu ili ojačaj zadnji stabilizator.")
        else:
            out["arb_need"] = need
    out["_notes"] = notes
    return out


def _roll_analytic(setup, v, out):
    ks = kphi_spring(20, 1.2)
    ka = kphi_arb(100)
    kf, kr = 2 * 10000, 10000
    ksum = 40000
    return [("Kr=20 N/mm, t=1.2 m: Kφ = 20000·1.44/2 = 14400 N·m/rad", ks, 14400.0, 1e-9),
            ("stabilizator 100 N·m/deg = 100·57.2958 = 5729.58 N·m/rad", ka, 5729.58, 1e-6),
            ("Kφ prednje = 2× zadnje: udeo napred = 2/3", kf / (kf + kr), 2 / 3, 1e-9),
            ("m=300, h=0.30, hra=0.05, ΣKφ=40000: φ = 75/(40000−735.75)·9.81 = 1.0738 deg/g",
             roll_gradient(300, 0.30, 0.05, ksum), 1.0738, 2e-4),
            ("cilj 0.6, zadnja 20000, opruge napred 14400: bar = (30000−14400)/57.2958 = 272.27 N·m/deg",
             arb_for_share(0.6, 20000, 14400), 272.27, 1e-4)]


def _roll_check(v, out, setup):
    car = car_of(setup)
    r = roll_model(v, G)
    checks = [("gradijent valjanja se slaže sa modelom vozila", math.isclose(out["grad"], math.degrees(car.roll_angle(G)), rel_tol=1e-6)),
              ("prenos po osovinama se slaže sa modelom vozila",
               all(math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6) for a, b in zip((out["dfz_f"], out["dfz_r"]), car.transfer(G)))),
              ("ravnoteža momenata oko ose valjanja je ispunjena",
               math.isclose(r["ksum"] * r["phi"] - v["mass"] * G * r["arm"] * r["phi"], v["mass"] * G * r["arm"], rel_tol=1e-9))]
    if "arb_need" in out:
        back = dict(v, arb_f=out["arb_need"])
        checks.append(("obrnut račun vraća ciljni udeo", math.isclose(roll_model(back, G)["share"], v["target_share"], rel_tol=1e-9)))
    return checks


def _say_roll(v, o):
    text = (f"Krutost valjanja napred je {o['k_f']:.0f}, pozadi {o['k_r']:.0f} N·m/rad, udeo napred {o['share'] * 100:.0f} posto. "
            f"Valjanje je {o['grad']:.2f} deg/g, a prednja osovina nosi {o['tshare'] * 100:.0f} posto prenosa opterećenja.")
    if o.get("arb_need") is not None:
        text += f" Za udeo {v['target_share'] * 100:.0f} posto treba prednji stabilizator od {o['arb_need']:.0f} N·m/deg."
    return text


ROLL = Calc(
    "stabilizator", "Stabilizator i raspodela krutosti valjanja",
    "Kφ_opruge = Kr · t² / 2 [N·m/rad];  Kφ_stab = K_arb · 57.2958;  udeo = Kφ_napred / (Kφ_napred + Kφ_pozadi);  "
    "φ/ay = m·(h − h_osa) / (ΣKφ − m·g·(h − h_osa))",
    f"{RCVD}, poglavlje o prenosu opterećenja i krutosti valjanja; {GILL}",
    "Krutost valjanja kaže koliko se karoserija opire naginjanju u krivini. Daju je opruge (preko razmaka točkova) i stabilizator. "
    "Udeo napred je koliki deo te krutosti nosi prednja osovina.",
    "Osovina sa većim udelom krutosti preuzima veći deo prenosa opterećenja i prva gubi prianjanje: veći udeo napred vodi "
    "u podupravljanje, manji u preupravljanje.",
    "Tvrđi stabilizator: manje valjanja i veći prenos opterećenja na toj osovini, pa ta osovina ranije klizi.",
    "Mekši stabilizator: više valjanja, a prenos opterećenja se prebacuje na drugu osovinu.",
    ROLL_INPUTS + [I("target_share", "Ciljni udeo krutosti napred", "", 0.2, 0.8, (0.45, 0.65), optional=True,
                     info="Ako želiš koliki stabilizator napred daje ciljnu raspodelu, zadaj udeo (0.55 znači 55 posto), inače preskoči.")],
    [O("ks_f", "Krutost valjanja od opruga napred", "N·m/rad", sane=(1, 1e6), card=False),
     O("ks_r", "Krutost valjanja od opruga pozadi", "N·m/rad", sane=(1, 1e6), card=False),
     O("ka_f", "Doprinos stabilizatora napred", "N·m/rad", sane=(0, 1e6), card=False),
     O("ka_r", "Doprinos stabilizatora pozadi", "N·m/rad", sane=(0, 1e6), card=False),
     O("k_f", "Krutost valjanja napred", "N·m/rad", sane=(1, 1e6)), O("k_r", "Krutost valjanja pozadi", "N·m/rad", sane=(1, 1e6)),
     O("share", "Udeo krutosti napred", "", sane=(0.05, 0.95), limit="roll_stiffness_front_share"),
     O("grad", "Gradijent valjanja", "deg/g", sane=(0.05, 6), limit="roll_gradient"),
     O("dfz_f", "Prenos opterećenja napred pri 1 g", "N", sane=(0, 1e4), card=False),
     O("dfz_r", "Prenos opterećenja pozadi pri 1 g", "N", sane=(0, 1e4), card=False),
     O("tshare", "Udeo prenosa napred", "", sane=(0.05, 0.95)),
     O("tshare_err", "Odstupanje udela prenosa od cilja", "", sane=(0, 1), limit="transfer_share_error", card=False),
     O("arb_need", "Potreban prednji stabilizator", "N·m/deg", sane=(0, 5000))],
    _roll, _roll_analytic, _free, _roll_check, _say_roll)


def _prenos(v: dict, setup: dict) -> dict:
    m, h, L = v["mass"], v["h"] / 1000, v["wheelbase"] / 1000
    ay, ax = v["ay"] * G, v["ax"] * G
    r = roll_model(v, ay)
    t = (v["track_f"] + v["track_r"]) / 2
    car = car_of(setup)
    loads = car.loads(ay, v["speed"], ax)
    df = car.downforce(v["speed"])
    out = {"lat_total": m * ay * h / t, "long_total": m * ax * h / L, "geo_f": r["geo_f"], "el_f": r["el_f"],
           "geo_r": r["geo_r"], "el_r": r["el_r"], "dfz_f": r["dfz_f"], "dfz_r": r["dfz_r"],
           "axles": r["dfz_f"] + r["dfz_r"], "fi": loads[0], "fo": loads[1], "ri": loads[2], "ro": loads[3],
           "sum": sum(loads), "weight": m * G + df, "front_axle": loads[0] + loads[1],
           "front_expect": m * G * v["fw"] + df * car.aero_f - m * ax * h / L}
    return out


def _prenos_analytic(setup, v, out):
    m, ay, h, t, ax, L = 300, 1.2, 0.30, 1.2, 1.0, 1.6
    return [("m=300 kg, ay=1.2 g, h=0.30 m, t=1.2 m: ΔFz = 300·1.2·9.81·0.30/1.2 = 882.9 N", m * ay * G * h / t, 882.9, 1e-9),
            ("ax=1 g, L=1.6 m: Δ = 300·9.81·0.30/1.6 = 551.81 N", m * ax * G * h / L, 551.8125, 1e-9)]


def _prenos_check(v, out, setup):
    car = car_of(setup)
    ay = v["ay"] * G
    r = roll_model(v, ay)
    lat = out["lat_total"]
    lifted = min(out["fi"], out["fo"], out["ri"], out["ro"]) <= 1e-6
    return [("zbir sva četiri točka jednak je težini plus potisku vazduha", math.isclose(out["sum"], out["weight"], rel_tol=1e-9)),
            ("prednja osovina nosi statiku plus aero minus prenos pri ubrzanju", math.isclose(out["front_axle"], out["front_expect"], rel_tol=1e-6, abs_tol=1e-6)),
            ("prenos po osovinama se slaže sa modelom vozila",
             all(math.isclose(a, b, rel_tol=1e-6, abs_tol=1e-6) for a, b in zip((out["dfz_f"], out["dfz_r"]), car.transfer(ay)))),
            ("zbir prenosa po osovinama je u 6 posto od m·ay·h/t", abs(out["axles"] - lat) <= 0.06 * abs(lat) + 1.0),
            ("ravnoteža momenata oko ose valjanja je ispunjena",
             math.isclose(r["ksum"] * r["phi"] - v["mass"] * G * r["arm"] * r["phi"], v["mass"] * ay * r["arm"], rel_tol=1e-9, abs_tol=1e-9)),
            ("nijedan točak se ne odiže od tla (inače model prenosa ne važi)", not lifted)]


def _say_prenos(v, o):
    return (f"Pri {v['ay']:g} g bočno prenos je ukupno {o['lat_total']:.0f} N, od toga napred {o['dfz_f']:.0f} N "
            f"(geometrijski {o['geo_f']:.0f}, elastični {o['el_f']:.0f}) i pozadi {o['dfz_r']:.0f} N. Pri {v['ax']:g} g "
            f"uzdužno prenos je {o['long_total']:.0f} N. Opterećenja točkova: napred {o['fi']:.0f} i {o['fo']:.0f} N, "
            f"pozadi {o['ri']:.0f} i {o['ro']:.0f} N, zbir {o['sum']:.0f} N.")


TRANSFER = Calc(
    "prenos", "Prenos opterećenja",
    "ΔFz_bočno = m · ay · h / t;  ΔFz_uzdužno = m · ax · h / L;  po osovini: geometrijski m_osovine·ay·h_centra / t "
    "+ elastični Kφ·φ / t;  zbir opterećenja točkova = m·g + potisak vazduha",
    f"{RCVD}, poglavlje o prenosu opterećenja; {GILL}",
    "Kada skrećeš ili kočiš, težina se prebacuje sa nekih točkova na druge, jer težište lebdi iznad tla. Bočni prenos ide sa "
    "unutrašnjih na spoljašnje točkove, uzdužni sa prednjih na zadnje (ili obrnuto). Ukupna težina ostaje ista.",
    "Guma daje manje prianjanja po njutnu što je više opterećena, pa prenos smanjuje ukupno prianjanje osovine. Gde je prenos veći, tu se prianjanje više gubi.",
    "Veći prenos: viša težišta, veća ubrzanja ili uži trag; unutrašnji točak se rasterećuje i može da se odigne.",
    "Manji prenos: niže težište i širi trag; opterećenja su ravnomernija i guma bolje koristi prianjanje.",
    quiet(ROLL_INPUTS, "arb_f", "arb_r") + [
        I("wheelbase", "Međuosovinsko rastojanje", "mm", 500, 5000, (1500, 1800), ask=False, path=("vehicle", "wheelbase"),
          info="Rastojanje između prednje i zadnje osovine."),
        I("ay", "Bočno ubrzanje", "g", -4, 4, (0, 2.5), info="Koliko jako skrećeš, u jedinicama g (1 g je težina)."),
        I("ax", "Uzdužno ubrzanje", "g", -4, 4, (-2, 1.5), info="Ubrzanje je pozitivno, kočenje negativno, u g."),
        I("speed", "Brzina", "m/s", 0, 60, (0, 30), info="Brzina vozila; od nje zavisi potisak vazduha na točkove.")],
    [O("lat_total", "Bočni prenos ukupno", "N", sane=(-1e5, 1e5)), O("long_total", "Uzdužni prenos", "N", sane=(-1e5, 1e5)),
     O("geo_f", "Geometrijski prenos napred", "N", sane=(-1e5, 1e5), card=False),
     O("el_f", "Elastični prenos napred", "N", sane=(-1e5, 1e5), card=False),
     O("geo_r", "Geometrijski prenos pozadi", "N", sane=(-1e5, 1e5), card=False),
     O("el_r", "Elastični prenos pozadi", "N", sane=(-1e5, 1e5), card=False),
     O("dfz_f", "Prenos napred", "N", sane=(-1e5, 1e5)), O("dfz_r", "Prenos pozadi", "N", sane=(-1e5, 1e5)),
     O("axles", "Zbir prenosa po osovinama", "N", sane=(-1e5, 1e5), card=False),
     O("fi", "Opterećenje napred unutra", "N", sane=(0, 1e5)), O("fo", "Opterećenje napred spolja", "N", sane=(0, 1e5)),
     O("ri", "Opterećenje pozadi unutra", "N", sane=(0, 1e5)), O("ro", "Opterećenje pozadi spolja", "N", sane=(0, 1e5)),
     O("sum", "Zbir opterećenja", "N", sane=(1, 1e5)), O("weight", "Težina plus potisak", "N", sane=(1, 1e5), card=False),
     O("front_axle", "Opterećenje prednje osovine", "N", sane=(0, 1e5), card=False),
     O("front_expect", "Očekivano opterećenje prednje osovine", "N", sane=(0, 1e5), card=False)],
    _prenos, _prenos_analytic, lambda s: {**_free(s), "ay": (1.4, "pretpostavka"), "ax": (0.3, "pretpostavka"), "speed": (12.0, "pretpostavka")},
    _prenos_check, _say_prenos)

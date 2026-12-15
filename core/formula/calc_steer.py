from __future__ import annotations

import math

from core.formula import kinematics, scenarios, steering
from core.formula.calc_base import Calc, I, O, geometry_origin
from core.formula.calc_chassis import GILL, RCVD, car_of, statics
from core.formula.vehicle import G

DIXON = "Dixon, Tires, Suspension and Handling, poglavlja o geometriji upravljanja i ovešenja"
STEER_REF = f"{RCVD}, poglavlje o upravljanju; {DIXON}"


def _ack_free(setup: dict) -> dict:
    g = geometry_origin(setup, "front")
    return {"mean": (steering.REFERENCE_STEER, "pretpostavka"), "track": (steering.track(setup), g),
            "ack_now": (steering.effective_ackermann(setup), g)}


def _cot(x: float) -> float:
    return 1 / math.tan(math.radians(x))


def _ackermann(v: dict, setup: dict) -> dict:
    L, t, mean = v["wheelbase"], v["track"], v["mean"]
    rack = steering.rack_for(setup, mean)
    a, b = steering.wheel_angles(setup, rack)
    inner, outer = (a, b) if a + b > 0 else (-b, -a)
    ideal = steering.ideal_outer(inner, L, t)
    rec = scenarios.ackermann(setup)
    return {"inner": inner, "outer": outer, "ideal_outer": ideal, "error": outer - ideal,
            "pct": steering.percent(inner, outer, L, t), "pct_model": steering.effective_ackermann(setup),
            "cot_gap": _cot(ideal) - _cot(inner), "t_over_l": t / L, "loss": rec.before, "best": rec.numbers["best"],
            "_notes": [f"Preporuka iz modela prianjanja: {rec.finding} {rec.advice}"]}


def _ack_analytic(setup, v, out):
    ideal = steering.ideal_outer(20.0, 1600, 1200)
    return [("t=1200, L=1600, unutrašnji 20°: cot(spoljašnji) = cot20° + 0.75 = 3.49748, spoljašnji = 15.9563°", ideal, 15.9563, 1e-5),
            ("isti slučaj: cot(spoljašnji) − cot(unutrašnji) = t/L = 0.75", _cot(ideal) - _cot(20.0), 0.75, 1e-9),
            ("potpuni Ackermann (spoljašnji = idealni) je 100 posto", steering.percent(20.0, ideal, 1600, 1200), 100.0, 1e-9),
            ("paralelni točkovi (spoljašnji = unutrašnji) su 0 posto", steering.percent(20.0, 20.0, 1600, 1200), 0.0, 1e-9)]


def _ack_check(v, out, setup):
    geo = steering.geometric_ackermann(setup, v["mean"])
    return [("idealni ugao zadovoljava cot(spoljašnji) − cot(unutrašnji) = t/L", math.isclose(out["cot_gap"], out["t_over_l"], rel_tol=1e-9)),
            ("procenat iz uglova se slaže sa postojećim računom geometrije", abs(out["pct"] - geo) < 0.5)]


def _say_ack(v, o):
    return (f"Pri srednjem uglu {v['mean']:g} deg unutrašnji točak ide {o['inner']:.2f}, a spoljašnji {o['outer']:.2f} deg; "
            f"idealni spoljašnji bi bio {o['ideal_outer']:.2f} deg. Ackermann iz geometrije je {o['pct']:.0f} posto. "
            f"Model prianjanja za skidpad gubi {o['loss']:.1f} posto bočne sile napred u odnosu na najbolji Ackermann ({o['best']:.0f} posto).")


ACKERMANN = Calc(
    "ackermann", "Ackermann geometrija upravljanja",
    "cot(δ_spolj) − cot(δ_unutr) = t / L;  Ackermann % = (δ_unutr − δ_spolj) / (δ_unutr − δ_idealni_spolj) · 100",
    STEER_REF,
    "U krivini unutrašnji točak prelazi manji krug od spoljašnjeg pa mora da se okrene više. Potpuni Ackermann (100 posto) je "
    "geometrija u kojoj su oba točka okrenuta tačno prema istoj tački, a 0 posto znači paralelne točkove.",
    "Utiče na to koliko oba prednja točka rade zajedno u sporim krivinama kao skidpad; pogrešan Ackermann troši bočnu silu i gume.",
    "Više Ackermanna: unutrašnji točak se jače zaokreće, pogodno za spore uske krivine, ali se pri velikim uglovima gubi bočna sila spoljašnjeg točka.",
    "Manje Ackermanna: točkovi su bliži paralelnim, pogodno za brze krivine gde su uglovi mali i gume klize pod većim uglom.",
    [I("mean", "Srednji ugao točkova", "deg", 0.1, 45, (5, 25), info="Prosek uglova prednjih točkova na kojem računamo Ackermann; 20 je uobičajena referenca."),
     I("wheelbase", "Međuosovinsko rastojanje", "mm", 500, 5000, (1500, 1800), ask=False, path=("vehicle", "wheelbase"),
       info="Rastojanje između prednje i zadnje osovine."),
     I("track", "Trag napred", "mm", 500, 2500, (1000, 1400), ask=False, derived=True, info="Razmak prednjih točkova, izračunat iz geometrije."),
     I("ack_now", "Ackermann u modelu", "%", -200, 300, (30, 100), ask=False, derived=True,
       info="Ackermann koji model prianjanja trenutno koristi.")],
    [O("inner", "Unutrašnji točak", "deg", sane=(0, 60)), O("outer", "Spoljašnji točak", "deg", sane=(0, 60)),
     O("ideal_outer", "Idealni spoljašnji točak", "deg", sane=(0, 60)),
     O("error", "Odstupanje spoljašnjeg od idealnog", "deg", sane=(-30, 30)),
     O("pct", "Ackermann iz geometrije", "%", (30, 100), sane=(-300, 400), digits=3),
     O("pct_model", "Ackermann u modelu", "%", sane=(-300, 400), digits=3, card=False),
     O("cot_gap", "cot(spoljašnji) − cot(unutrašnji)", "", sane=(0, 5), card=False),
     O("t_over_l", "t / L", "", sane=(0, 5), card=False),
     O("loss", "Gubitak bočne sile napred", "%", sane=(0, 100), limit="ackermann_loss"),
     O("best", "Najbolji Ackermann za skidpad", "%", sane=(-100, 200), digits=3)],
    _ackermann, _ack_analytic, _ack_free, _ack_check, _say_ack)


def _rack(v: dict, setup: dict) -> dict:
    L, trav, rpr = v["wheelbase"] / 1000, v["rack_travel"], v["rack_per_rev"]
    mean = math.degrees(math.atan(L / v["radius"]))
    need = steering.rack_for(setup, mean)
    a, b = steering.wheel_angles(setup, trav)
    top = abs(a + b) / 2
    return {"lock_turns": 2 * trav / rpr, "ratio": steering.ratio(setup), "mean": mean, "rack_need": need,
            "wheel_deg": need / rpr * 360, "rack_use": need / trav, "max_angle": top,
            "min_radius": L / math.tan(math.radians(top)), "mean_back": steering.wheel_angles(setup, need)}


def _rack_analytic(setup, v, out):
    return [("85 mm/krug, hod ±32 mm: 2·32/85 = 0.7529 kruga od graničnika do graničnika", 2 * 32 / 85, 0.752941, 1e-6),
            ("R=9.125 m, L=1.55 m: srednji ugao = atan(1.55/9.125) = 9.6395°", math.degrees(math.atan(1.55 / 9.125)), 9.6395, 1e-4),
            ("21.25 mm letve pri 85 mm/krug je četvrtina kruga = 90° na volanu", 21.25 / 85 * 360, 90.0, 1e-9)]


def _rack_check(v, out, setup):
    a, b = out["mean_back"]
    guess = out["wheel_deg"] / out["mean"]
    return [("letva za izračunati ugao vraća traženi srednji ugao", abs(abs(a + b) / 2 - out["mean"]) < 0.01),
            ("ugao volana prema uglu točka je blizu odnosa upravljanja (linearnost 15 posto)", abs(guess / out["ratio"] - 1) < 0.15)]


def _say_rack(v, o):
    return (f"Letva pomera {v['rack_per_rev']:g} mm po krugu volana, odnos upravljanja je {o['ratio']:.2f}:1 i od graničnika do "
            f"graničnika ima {o['lock_turns']:.2f} kruga. Za krivinu poluprečnika {v['radius']:g} m treba srednji ugao {o['mean']:.1f} deg, "
            f"to jest {o['rack_need']:.1f} mm letve ({o['rack_use'] * 100:.0f} posto hoda) i {o['wheel_deg']:.0f} deg na volanu. "
            f"Najmanji poluprečnik pri punom hodu je {o['min_radius']:.1f} m.")


RACK = Calc(
    "letva", "Letva volana i odnos upravljanja",
    "krugova od kraja do kraja = 2 · hod_letve / hod_po_krugu;  δ_srednji = atan(L / R);  ugao volana = potreban_hod / hod_po_krugu · 360°",
    STEER_REF,
    "Letva je šipka koja pomera točkove levo-desno. Hod po krugu kaže koliko se letva pomeri za jedan pun krug volana, a odnos "
    "upravljanja koliko stepeni okreneš volan za jedan stepen skretanja točkova.",
    "Određuje koliko moraš da okreneš volan u krivini i da li uopšte možeš da skreneš dovoljno oštro, na primer na skidpadu ili u ukosnici.",
    "Više mm po krugu: sporiji, mirniji volan i manja sila ruke, ali moraš više da ga okrećeš, a oštre krivine mogu da postanu nedostižne.",
    "Manje mm po krugu: brz, direktan volan, ali veća sila na volanu i osetljivija reakcija.",
    [I("rack_per_rev", "Hod letve po krugu volana", "mm/krug", 10, 300, (50, 120), path=("steering", "rack_per_rev"),
       info="Koliko milimetara se letva pomeri kada volan okreneš jedan pun krug."),
     I("rack_travel", "Hod letve u jednu stranu", "mm", 5, 100, (20, 50), path=("steering", "rack_travel"),
       info="Koliko se letva najviše pomeri iz sredine do graničnika."),
     I("radius", "Poluprečnik krivine", "m", 1.5, 200, (3, 100), info="Poluprečnik krivine koju želiš da prođeš; skidpad je 9.125 m."),
     I("wheelbase", "Međuosovinsko rastojanje", "mm", 500, 5000, (1500, 1800), ask=False, path=("vehicle", "wheelbase"),
       info="Rastojanje između osovina.")],
    [O("lock_turns", "Krugova od kraja do kraja", "", (0.5, 1.5), sane=(0.05, 20)),
     O("ratio", "Odnos upravljanja", "", (3, 8), sane=(0.5, 50), digits=3), O("mean", "Potreban srednji ugao točkova", "deg", sane=(0, 60)),
     O("rack_need", "Potreban hod letve", "mm", sane=(0, 150)), O("wheel_deg", "Potreban ugao volana", "deg", sane=(0, 1500)),
     O("rack_use", "Iskorišćen deo hoda letve", "", sane=(0, 2), limit="rack_use"),
     O("max_angle", "Najveći ugao točkova pri punom hodu", "deg", sane=(1, 70)),
     O("min_radius", "Najmanji poluprečnik pri punom hodu", "m", sane=(0.5, 100))],
    _rack, _rack_analytic, lambda s: {"radius": (9.125, "pretpostavka")}, _rack_check, _say_rack)


def _wheel(v: dict, setup: dict) -> dict:
    hand = scenarios.hand_force(setup, v["radius"])
    kb = steering.kickback(setup, -v["curb"])
    return {"hand": hand, "kick": kb["hand_force"], "torque": hand * v["wheel_radius"] / 1000,
            "kick_rack": kb["rack_force"], "kick_torque": kb["torque"], "kick_raw": kb}


def _wheel_analytic(setup, v, out):
    zero = steering.effort(setup, 0.0, (0.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0))
    return [("bez opterećenja ostaje samo trenje kolone: F = trenje / poluprečnik volana", zero["hand_force"],
             v["friction"] / (v["wheel_radius"] / 1000), 1e-9),
            ("trenje 0.4 N·m na volanu poluprečnika 125 mm daje 3.2 N", 0.4 / 0.125, 3.2, 1e-9)]


def _wheel_check(v, out, setup):
    kb = out["kick_raw"]
    return [("moment na volanu je sila ruke puta poluprečnik volana", math.isclose(out["torque"], out["hand"] * v["wheel_radius"] / 1000, rel_tol=1e-9)),
            ("sila ruke pri udaru je moment kolone / poluprečnik volana", math.isclose(kb["hand_force"], kb["torque"] / (v["wheel_radius"] / 1000), rel_tol=1e-9))]


def _say_wheel(v, o):
    return (f"U krivini poluprečnika {v['radius']:g} m sila ruke na volanu je najviše {o['hand']:.0f} N, a pri udaru u ivičnjak "
            f"od {v['curb']:g} N na točku vraća se {o['kick']:.0f} N na volanu.")


WHEEL = Calc(
    "volan", "Sila ruke na volanu",
    "F_ruke = (F_letve · hod_po_radijanu + trenje_kolone) / r_volana;  kickback: isti račun za uzdužnu silu udara na točku",
    STEER_REF,
    "To je sila kojom ruka mora da drži volan: sila gume na točak pravi moment oko osovinice rukavca, letva ga prenosi na volan.",
    "Pretežak volan zamara vozača, a premali gubi osećaj puta; kickback je udar koji ti vraća volan u ruku posle ivičnjaka.",
    "Veća sila: veći caster i trail, manji hod letve po krugu ili veće opterećenje prednjih točkova.",
    "Manja sila: manji caster, veći hod po krugu ili veći volan, ali sa manje osećaja puta.",
    [I("radius", "Poluprečnik krivine", "m", 1.5, 200, (3, 100), info="Poluprečnik krivine u kojoj tražiš silu; skidpad je 9.125 m."),
     I("curb", "Sila udara u ivičnjak", "N", 0, 10000, (200, 2000), info="Uzdužna sila na točku pri udaru u ivičnjak."),
     I("wheel_radius", "Poluprečnik volana", "mm", 50, 250, (100, 140), path=("steering", "wheel_radius"), info="Poluprečnik venca volana."),
     I("friction", "Trenje kolone", "N·m", 0, 5, (0.1, 1.0), path=("steering", "column_friction"), info="Trenje u koloni upravljanja, mereno na volanu."),
     I("rack_per_rev", "Hod letve po krugu volana", "mm/krug", 10, 300, (50, 120), ask=False, path=("steering", "rack_per_rev"),
       info="Koliko se letva pomeri po krugu volana.")],
    [O("hand", "Najveća sila ruke u krivini", "N", sane=(0, 2000), limit="heavy_steering"),
     O("kick", "Sila ruke pri udaru u ivičnjak", "N", sane=(0, 2000), limit="kickback"),
     O("torque", "Moment na volanu u krivini", "N·m", sane=(0, 200)),
     O("kick_rack", "Sila u letvi pri udaru", "N", sane=(0, 1e5), card=False),
     O("kick_torque", "Moment na volanu pri udaru", "N·m", sane=(0, 200), card=False)],
    _wheel, _wheel_analytic, lambda s: {"radius": (9.125, "pretpostavka"), "curb": (800.0, "pretpostavka")}, _wheel_check, _say_wheel)


def _geo_free(setup: dict) -> dict:
    sf, sr = statics(setup)
    gf, gr = geometry_origin(setup, "front"), geometry_origin(setup, "rear")
    return {"camber_f": (sf["camber"], gf), "camber_r": (sr["camber"], gr), "toe_f": (sf["toe"], gf), "toe_r": (sr["toe"], gr)}


def _geometry(v: dict, setup: dict) -> dict:
    out = {}
    for a, s in zip("fr", statics(setup)):
        out.update({"rc_" + a: s["roll_center"], "mr_" + a: s["motion_ratio"], "cg_" + a: s["camber_gain"],
                    "bs_" + a: abs(s["bump_steer"]), "caster_" + a: s["caster"], "kp_" + a: s["kingpin"],
                    "scrub_" + a: abs(s["scrub"]), "trail_" + a: s["trail"], "camber_" + a: s["camber"], "toe_" + a: s["toe"]})
    out["rc_mig"] = abs(scenarios.roll_migration(setup))
    return out


def hardpoint_angles(setup: dict, axle: str) -> tuple[float, float]:
    p = setup[axle]
    lo, up = p["lbj"], p["ubj"]
    dz = up[2] - lo[2]
    return math.degrees(math.atan((lo[0] - up[0]) / dz)), math.degrees(math.atan((lo[1] - up[1]) / dz))


def _geo_analytic(setup, v, out):
    rows = []
    for a, name in (("front", "f"), ("rear", "r")):
        caster, kp = hardpoint_angles(setup, a)
        rows.append((f"caster {a} iz tačaka kugli: atan((x_donje − x_gornje)/Δz)", out["caster_" + name], caster, 2e-3))
        rows.append((f"kingpin {a} iz tačaka kugli: atan((y_donje − y_gornje)/Δz)", out["kp_" + name], kp, 2e-3))
    return rows


def _geo_check(v, out, setup):
    checks = []
    for a, name in (("front", "f"), ("rear", "r")):
        c = kinematics.corner(setup, a)
        small = (c.solve(0.5).camber - c.solve(-0.5).camber) / 1.0
        checks.append((f"camber gain {name} je isti za korak 1 mm i 0.5 mm (konvergencija)", math.isclose(small, out["cg_" + name], rel_tol=0.05, abs_tol=1e-4)))
        checks.append((f"statički camber {name} u geometriji jednak je zadatom u setupu", abs(out["camber_" + name] - setup[a]["static_camber"]) < 0.05))
    return checks


def _say_geo(v, o):
    return (f"Napred: centar valjanja {o['rc_f']:.0f} mm, motion ratio {o['mr_f']:.2f}, camber gain {o['cg_f']:.3f} deg/mm, bump steer "
            f"{o['bs_f']:.4f} deg/mm, caster {o['caster_f']:.1f}, kingpin {o['kp_f']:.1f}, scrub {o['scrub_f']:.0f} mm, trail {o['trail_f']:.0f} mm. "
            f"Pozadi: centar valjanja {o['rc_r']:.0f} mm, motion ratio {o['mr_r']:.2f}, camber gain {o['cg_r']:.3f} deg/mm.")


def _geo_out() -> list:
    rows = []
    for a, w in (("f", "napred"), ("r", "pozadi")):
        rows += [O("rc_" + a, f"Centar valjanja {w}", "mm", sane=(-300, 600), limit="roll_center_height"),
                 O("mr_" + a, f"Motion ratio {w}", "", (0.6, 1.3), sane=(0.05, 3)),
                 O("cg_" + a, f"Camber gain {w}", "deg/mm", sane=(-0.5, 0.5), digits=3),
                 O("bs_" + a, f"Bump steer {w} (apsolutno)", "deg/mm", sane=(0, 0.5), limit="bump_steer", digits=3),
                 O("caster_" + a, f"Caster {w}", "deg", (3, 7) if a == "f" else None, sane=(-10, 25), limit="caster" if a == "f" else ""),
                 O("kp_" + a, f"Kingpin {w}", "deg", (3, 10), sane=(-5, 30)),
                 O("scrub_" + a, f"Scrub radius {w} (apsolutno)", "mm", sane=(0, 150), limit="scrub"),
                 O("trail_" + a, f"Mehanički trail {w}", "mm", (10, 40) if a == "f" else None, sane=(-50, 150), card=a == "f"),
                 O("camber_" + a, f"Statički camber {w}", "deg", sane=(-15, 10), card=False),
                 O("toe_" + a, f"Statički trap {w}", "deg", sane=(-5, 5), card=False)]
    return rows + [O("rc_mig", "Pomeranje centra valjanja pri 2° valjanja", "mm", sane=(0, 300), limit="roll_center_migration")]


GEOMETRY = Calc(
    "geometrija", "Geometrija ovešenja iz trenutnih tačaka",
    "centar valjanja = presek pravaca kroz kontakt i trenutni centar ramena;  caster = atan(Δx / Δz), kingpin = atan(Δy / Δz) između kugli;  "
    "camber gain = Δcamber / Δhod",
    f"{RCVD}, poglavlja o kinematici ovešenja; {DIXON}",
    "Geometrija ovešenja kaže kako se točak pomera pri hodu i valjanju: koliko se naginje (camber gain), skreće sam od sebe "
    "(bump steer), gde je centar valjanja i kako je nagnuta osovinica rukavca (caster, kingpin, scrub, trail).",
    "Ove veličine određuju koliko guma održava kontakt u krivini, koliko se osećaju udari u volanu i koliko se menja ponašanje pri valjanju.",
    "Veći camber gain, bump steer ili scrub: točak se jače sam naginje ili skreće sa hodom i volan trza; viši centar valjanja: više prenosa kroz ramena.",
    "Manji bump steer i scrub: mirnije i predvidljivije ponašanje, ali premali caster i trail daju slab osećaj i vraćanje volana.",
    [I("camber_f", "Statički camber napred", "deg", -15, 10, (-3, -1), ask=False, derived=True, info="Nagib prednjeg točka u mirovanju."),
     I("camber_r", "Statički camber pozadi", "deg", -15, 10, (-3, -1), ask=False, derived=True, info="Nagib zadnjeg točka u mirovanju."),
     I("toe_f", "Statički trap napred", "deg", -5, 5, (-0.3, 0.3), ask=False, derived=True, info="Zaokret prednjeg točka u mirovanju."),
     I("toe_r", "Statički trap pozadi", "deg", -5, 5, (-0.3, 0.3), ask=False, derived=True, info="Zaokret zadnjeg točka u mirovanju.")],
    _geo_out(), _geometry, _geo_analytic, _geo_free, _geo_check, _say_geo)


def _settings(v: dict, setup: dict) -> dict:
    out = {}
    for a, s in zip("fr", statics(setup)):
        out.update({"camber_" + a: s["camber"], "toe_" + a: s["toe"], "caster_" + a: s["caster"]})
    out["_notes"] = [
        f"Camber {out['camber_f']:.2f} deg napred: negativan camber poboljšava prianjanje spoljašnje gume u krivini, a smanjuje "
        f"kontakt pri ravnoj vožnji, kočenju i ubrzanju.",
        f"Trap {out['toe_f']:.2f} deg napred: mali trap ubrzava reakciju na volan; veliki, u bilo kom smeru, greje i troši gume i povećava otpor.",
        f"Caster {out['caster_f']:.1f} deg napred: veći caster daje bolje vraćanje volana i osećaj, ali veću silu na volanu."]
    return out


def _set_analytic(setup, v, out):
    return [(f"caster {a} iz tačaka kugli: atan((x_donje − x_gornje)/Δz)", out["caster_" + n], hardpoint_angles(setup, a)[0], 2e-3)
            for a, n in (("front", "f"), ("rear", "r"))]


def _set_check(v, out, setup):
    return [(f"{k} se posle promene čita nazad kao zadato", abs(out[k] - v[k]) < 0.02)
            for k in ("camber_f", "camber_r", "toe_f", "toe_r", "caster_f", "caster_r")]


def _say_set(v, o):
    return (f"Napred camber {o['camber_f']:.2f}, trap {o['toe_f']:.2f}, caster {o['caster_f']:.1f} deg; pozadi camber "
            f"{o['camber_r']:.2f}, trap {o['toe_r']:.2f}, caster {o['caster_r']:.1f} deg.")


SETTINGS = Calc(
    "podesavanje", "Podešavanje cambera, trapa i castera",
    "camber, trap i caster se čitaju iz položaja kugli posle promene;  caster = atan(Δx / Δz) između kugli",
    f"{DIXON}; {RCVD}, poglavlje o podešavanju ovešenja",
    "Camber je nagib točka gledan spreda, trap je koliko su točkovi okrenuti jedan prema drugom (kao stopala), a caster je nagib "
    "osovinice rukavca gledan sa strane, kao nagib viljuške bicikla.",
    "To su tri osnovna podešavanja kojima menjaš prianjanje, zagrevanje guma i osećaj volana bez zamene delova.",
    "Više negativnog cambera: bolje prianjanje u krivini, ali neravnomerno habanje i slabije kočenje; veći trap ili caster: više stabilnosti, ali teži volan i veći otpor.",
    "Manje cambera: ravnomerno habanje i bolja vuča u pravoj liniji, ali slabije prianjanje u krivini; manji trap i caster: lakši volan i manje stabilnosti.",
    [I("camber_f", "Camber napred", "deg", -10, 5, (-3, -1), change=("camber", "front"), info="Nagib prednjeg točka; negativno znači da je vrh točka nagnut ka sredini vozila."),
     I("camber_r", "Camber pozadi", "deg", -10, 5, (-3, -1), change=("camber", "rear"), info="Nagib zadnjeg točka u mirovanju."),
     I("toe_f", "Trap napred", "deg", -2, 2, (-0.3, 0.3), change=("toe", "front"), info="Zaokret prednjeg točka u mirovanju, u stepenima."),
     I("toe_r", "Trap pozadi", "deg", -2, 2, (-0.3, 0.3), change=("toe", "rear"), info="Zaokret zadnjeg točka u mirovanju."),
     I("caster_f", "Caster napred", "deg", 0, 15, (3, 7), change=("caster", "front"), info="Nagib osovinice rukavca gledan sa strane; veći daje bolje vraćanje volana."),
     I("caster_r", "Caster pozadi", "deg", 0, 15, (0, 7), ask=False, change=("caster", "rear"), info="Caster zadnje osovine, nema ulogu u upravljanju.")],
    [O("camber_f", "Camber napred", "deg", sane=(-15, 10), limit="camber_static"), O("camber_r", "Camber pozadi", "deg", sane=(-15, 10), limit="camber_static"),
     O("toe_f", "Trap napred", "deg", sane=(-5, 5), limit="toe_static"), O("toe_r", "Trap pozadi", "deg", sane=(-5, 5), limit="toe_static"),
     O("caster_f", "Caster napred", "deg", sane=(-5, 25), limit="caster"), O("caster_r", "Caster pozadi", "deg", sane=(-5, 25), card=False)],
    _settings, _set_analytic, None, _set_check, _say_set)


def _skidpad(v: dict, setup: dict) -> dict:
    car, R, frac = car_of(setup), v["radius"], v["fraction"]
    top = car.limit(radius=R)
    if not top.ok:
        raise ValueError("granica prianjanja na ovom poluprečniku nije pronađena")
    ay = frac * top.ay
    part = car.steady(ay, math.sqrt(ay * R))
    if not part.ok:
        raise ValueError(f"stacionarno rešenje na {frac * 100:.0f} posto granice nije pronađeno")
    lr = math.degrees(car.L / R)
    out = {"lr": lr, "time": 2 * math.pi * R / top.speed, "speed": top.speed, "ay_g": top.ay / G,
           "drive": car.setup["vehicle"]["drive"]}
    for tag, s in (("l", top), ("p", part)):
        sf, sr = sum(s.slips[:2]) / 2, sum(s.slips[2:]) / 2
        out.update({"steer_" + tag: s.steer, "slip_f_" + tag: sf, "slip_r_" + tag: sr, "diff_" + tag: sf - sr,
                    "rebuilt_" + tag: lr + sf - sr, "resid_" + tag: s.steer - (lr + sf - sr), "beta_" + tag: s.beta,
                    "roll_" + tag: s.roll, "balance_" + tag: s.front_use - s.rear_use})
    return out


def _skid_analytic(setup, v, out):
    return [("L=1.55 m, R=9.125 m: deg(L/R) = 0.169863·57.2958 = 9.7324°", math.degrees(1.55 / 9.125), 9.7324, 1e-5),
            ("vreme kruga = 2π·R / brzina", 2 * math.pi * v["radius"] / out["speed"], out["time"], 1e-9)]


def _skid_check(v, out, setup):
    return [("identitet na granici: ugao = deg(L/R) + prednje klizanje − zadnje klizanje (u 0.1°)", abs(out["resid_l"]) < 0.1),
            (f"identitet na {v['fraction'] * 100:.0f} posto granice (u 0.1°)", abs(out["resid_p"]) < 0.1)]


def _say_skid(v, o):
    pc = f"{v['fraction'] * 100:.0f}"
    text = (f"Do oko {pc} posto granice ugao točkova je {o['steer_p']:.1f} deg, praktično jednak L/R = {o['lr']:.1f} deg, jer su klizanja "
            f"napred i pozadi gotovo ista (razlika {o['diff_p']:+.2f} deg). Na samoj granici ugao je {o['steer_l']:.1f} deg, a razlika "
            f"klizanja napred minus pozadi je {o['diff_l']:+.2f} deg. ")
    if o["diff_l"] < -0.5:
        axle = "pogonska zadnja osovina" if o["drive"] == "rear" else "zadnja osovina"
        text += (f"Niži ugao na granici nije greška računa: {axle} prva dostiže granicu klizanja, pa se auto zatvara u krivinu "
                 f"i treba manje volana (preupravljanje na granici).")
    elif o["diff_l"] > 0.5:
        text += "Viši ugao na granici znači da prednja osovina prva dostiže granicu klizanja (podupravljanje na granici)."
    else:
        text += "Obe osovine dostižu granicu skoro istovremeno, balans je neutralan."
    return text + f" Skidpad je {o['time']:.2f} s po krugu pri {o['ay_g']:.2f} g."


SKIDPAD = Calc(
    "skidpad", "Skidpad i razlaganje ugla volana",
    "ugao točkova = deg(L / R) + srednje klizanje napred − srednje klizanje pozadi;  vreme = 2π·R / v",
    f"{RCVD}, poglavlje o stacionarnom ponašanju u krivini (gradijent podupravljanja); {GILL}, poglavlje o ponašanju u krivini",
    "Ugao na koji treba okrenuti prednje točkove u krivini ima dva dela: geometrijski deo L/R (koliko je krivina oštra) i razliku "
    "koliko gume klize napred i pozadi. Ako gume klize jednako, ugao je tačno L/R.",
    "Kaže da li auto na granici podupravlja (prednja osovina klizi prva) ili preupravlja (zadnja klizi prva), i zašto se "
    "potrebni ugao menja kako se približavaš granici.",
    "Veća razlika klizanja napred minus pozadi znači podupravljanje: treba više volana nego što geometrija traži.",
    "Negativna razlika znači preupravljanje: treba manje volana, a zadnji kraj je blizu klizanja.",
    [I("radius", "Poluprečnik skidpada", "m", 3, 50, (7, 15), info="Poluprečnik kruga kojim se vozi; skidpad je 9.125 m."),
     I("fraction", "Udeo granice za poređenje", "", 0.5, 0.999, (0.9, 0.99), info="Koliki deo bočnog ubrzanja granice koristiš; 0.95 je 95 posto.")],
    [O("lr", "Geometrijski ugao deg(L/R)", "deg", sane=(0, 60)), O("time", "Vreme po krugu", "s", sane=(1, 30)),
     O("speed", "Brzina na granici", "m/s", sane=(1, 40), card=False), O("ay_g", "Bočno ubrzanje na granici", "g", sane=(0.1, 4)),
     O("steer_p", "Ugao točkova na udelu granice", "deg", sane=(0, 45)), O("steer_l", "Ugao točkova na granici", "deg", sane=(0, 45)),
     O("slip_f_p", "Srednje klizanje napred (udeo granice)", "deg", sane=(0, 30), card=False),
     O("slip_r_p", "Srednje klizanje pozadi (udeo granice)", "deg", sane=(0, 30), card=False),
     O("diff_p", "Klizanje napred − pozadi (udeo granice)", "deg", sane=(-20, 20)),
     O("slip_f_l", "Srednje klizanje napred (granica)", "deg", sane=(0, 30), card=False),
     O("slip_r_l", "Srednje klizanje pozadi (granica)", "deg", sane=(0, 30), card=False),
     O("diff_l", "Klizanje napred − pozadi (granica)", "deg", sane=(-20, 20)),
     O("rebuilt_p", "deg(L/R) + razlika klizanja (udeo granice)", "deg", sane=(0, 45), card=False),
     O("rebuilt_l", "deg(L/R) + razlika klizanja (granica)", "deg", sane=(0, 45), card=False),
     O("resid_p", "Ostatak identiteta (udeo granice)", "deg", sane=(-1, 1), card=False),
     O("resid_l", "Ostatak identiteta (granica)", "deg", sane=(-1, 1), card=False),
     O("beta_l", "Ugao klizanja vozila na granici", "deg", sane=(-30, 30), card=False),
     O("roll_l", "Valjanje na granici", "deg", sane=(-10, 10), card=False),
     O("balance_l", "Balans prednje − zadnje iskorišćenje", "", sane=(-2, 2), limit="balance", digits=3)],
    _skidpad, _skid_analytic, lambda s: {"radius": (9.125, "pretpostavka"), "fraction": (0.95, "pretpostavka")}, _skid_check, _say_skid)

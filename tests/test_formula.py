import copy
import math

import numpy as np
import pytest

from core.formula import kinematics, lapsim, logs, scenarios, setup as setups, steering, tire, vehicle, voice
from core.formula.desk import Desk

pytestmark = pytest.mark.formula


@pytest.fixture(scope="module")
def base():
    return setups.load()


def edit(base, **changes):
    out = copy.deepcopy(base)
    for path, value in changes.items():
        part, key = path.split("__")
        out[part][key] = value
    return out


def test_links_keep_their_length(base):
    c = kinematics.corner(base)
    for z, rack in ((-20, 0), (20, 0), (0, 15), (10, -10)):
        s = c.solve(z, rack)
        assert np.linalg.norm(s.ubj - s.lbj) == pytest.approx(c.upright, abs=1e-6)
        assert np.linalg.norm(s.tie_in - s.tie_out) == pytest.approx(c.tie, abs=1e-6)
        assert np.linalg.norm(s.rod_in - s.rod_out) == pytest.approx(c.rod, abs=1e-6)
        assert s.centre[2] - c.p["wheel_center"][2] == pytest.approx(z, abs=1e-6)


def planar(base, lower_in, upper_in):
    s = copy.deepcopy(base)
    f = s["front"]
    f.update(lca_front=[100, 200, lower_in], lca_rear=[-100, 200, lower_in], lbj=[0, 570, 120],
             uca_front=[100, 250, upper_in], uca_rear=[-100, 250, upper_in], ubj=[0, 550, 286],
             wheel_center=[0, 600, 203], static_camber=0.0, static_toe=0.0, tie_out=[60, 570, 120], tie_in=[60, 200, lower_in])
    return s


def test_roll_center_matches_instant_center_construction(base):
    s = planar(base, 105, 255)
    ml, mu = (120 - 105) / 370, (286 - 255) / 300
    y = (286 - mu * 550 - 120 + ml * 570) / (ml - mu)
    z = 120 + ml * (y - 570)
    assert kinematics.corner(s).roll_center()[0] == pytest.approx(600 * z / (600 - y), abs=0.15)


def test_parallel_equal_arms_do_not_change_camber(base):
    s = planar(base, 120, 286)
    s["front"].update(uca_front=[100, 180, 286], uca_rear=[-100, 180, 286])
    c = kinematics.corner(s)
    assert c.solve(20).camber == pytest.approx(0, abs=1e-6)
    assert c.solve(20).toe == pytest.approx(0, abs=1e-6)
    assert c.roll_center()[0] == pytest.approx(0, abs=0.01)


def test_static_angles_from_hardpoints(base):
    s = kinematics.corner(base).solve()
    f = base["front"]
    dz = f["ubj"][2] - f["lbj"][2]
    assert s.caster == pytest.approx(math.degrees(math.atan((f["lbj"][0] - f["ubj"][0]) / dz)))
    assert s.kingpin == pytest.approx(math.degrees(math.atan((f["lbj"][1] - f["ubj"][1]) / dz)))
    assert s.camber == pytest.approx(-1.5)


def test_motion_ratio_equals_spring_travel(base):
    c = kinematics.corner(base)
    assert c.motion_ratio() == pytest.approx(abs(c.solve(2).spring - c.solve(-2).spring) / 4, rel=1e-3)


@pytest.mark.parametrize("key,value", [("caster", 6), ("scrub", 10), ("kingpin", 4), ("bump_steer", 0.0), ("roll_center", 25),
                                       ("camber", -2.5)])
def test_parameters_reach_their_target(base, key, value):
    out = setups.change(base, key, value)
    assert setups.get(out, key) == pytest.approx(value, abs=0.02)
    assert base == setups.load()


def test_unreachable_geometry_is_an_error(base):
    with pytest.raises(kinematics.GeometryError):
        kinematics.corner(base).solve(400)


def test_ackermann_definition():
    inner, outer = steering.split(20, 100, 1550, 1200)
    assert 1 / math.tan(math.radians(outer)) - 1 / math.tan(math.radians(inner)) == pytest.approx(1200 / 1550)
    assert steering.percent(inner, outer, 1550, 1200) == pytest.approx(100)
    assert steering.percent(20, 20, 1550, 1200) == 0
    assert steering.percent(19, 20, 1550, 1200) < 0


@pytest.mark.parametrize("pct", [0, 25, 60])
def test_ackermann_can_be_built_into_the_geometry(base, pct):
    assert steering.geometric_ackermann(steering.fit_ackermann(base, pct)) == pytest.approx(pct, abs=0.5)


def test_steering_moment_grows_with_scrub_and_trail(base):
    far, near = setups.change(base, "scrub", 60), setups.change(base, "scrub", 15)
    assert steering.kickback(far)["moment"] > 3 * steering.kickback(near)["moment"]
    s = kinematics.corner(base).solve()
    k = (s.ubj - s.lbj) / np.linalg.norm(s.ubj - s.lbj)
    expect = -800 * s.scrub / 1000 * k[2]
    assert steering.kingpin_moment(kinematics.corner(base), 0, -800, 0, 0) == pytest.approx(-expect, rel=0.03)


def test_rack_force_is_virtual_work(base):
    c = kinematics.corner(base)
    h = 0.1
    work = math.radians(c.solve(0, -h).toe - c.solve(0, h).toe) / (2 * h / 1000)
    assert steering.rack_gain(c, 0) == pytest.approx(work, rel=1e-3)


def test_tire_peak_slope_and_symmetry(base):
    t = dict(base["tire"], camber_loss=0.0)
    assert max(tire.lateral(t, a / 10, 700) for a in range(200)) == pytest.approx(1.55 * 700, rel=1e-3)
    slope = tire.lateral(t, 0.01, 700) / math.radians(0.01)
    assert slope == pytest.approx(tire.cornering_stiffness(t, 700), rel=1e-3)
    assert tire.lateral(t, -4, 700) == pytest.approx(-tire.lateral(t, 4, 700))
    assert tire.mu(t, 1400) < tire.mu(t, 700)


def test_friction_ellipse_and_combined_slip(base):
    t = base["tire"]
    top = tire.mu(t, 700, "x") * 700
    assert tire.ellipse(t, 0, 700) == 1
    assert tire.ellipse(t, 0.6 * top, 700) == pytest.approx(0.8)
    assert tire.ellipse(t, 2 * top, 700) == 0
    for alpha in (0, 3, 8):
        for kappa in (0.0, 0.05, 0.2):
            fx, fy = tire.combined(t, alpha, kappa, 700)
            assert (fx / top) ** 2 + (fy / tire.peak_lateral(t, 700)) ** 2 <= 1.02


def test_load_transfer_adds_up(base):
    car = vehicle.Car(base)
    ay = 9.81
    moment = sum(dz * tr for dz, tr in zip(car.transfer(ay), car.track))
    hra = (car.hrc[0] * car.b + car.hrc[1] * car.a) / car.L
    lean = car.m * 9.81 * (car.h - hra) * car.roll_angle(ay)
    assert moment == pytest.approx(car.m * ay * car.h + lean, rel=1e-6)
    assert sum(car.loads(ay)) == pytest.approx(car.m * 9.81)


def test_four_wheel_model_agrees_with_the_bicycle_at_low_g(base):
    s = edit(base, steering__ackermann=0.0, tire__camber_shift=0.0, front__static_camber=0.0, rear__static_camber=0.0,
             rear__static_toe=0.0, vehicle__cd_a=0.0, vehicle__cl_a=0.0)
    car = vehicle.Car(s)
    s["tire"]["load_sens_y"] = 0.0
    car.curves = [([0, 0, 0], [0, 0, 0])] * 2
    got = car.understeer_gradient(radius=200, lo=0.02, hi=0.06)
    assert got == pytest.approx(car.bicycle_gradient(), abs=0.03)


def test_bicycle_analytic_gain_and_stability():
    m, iz, a, b, c, v = 280, 110, 0.8, 0.75, 35000, 15.0
    car = vehicle.Bicycle(m, iz, a, b, c, c, v)
    k = m / (a + b) * (b / c - a / c)
    assert car.yaw_gain() == pytest.approx(v / (a + b + k * v * v), rel=1e-9)
    assert car.response(0.0001)[0][0] == pytest.approx(car.yaw_gain(), rel=1e-4)
    critical = math.sqrt(-(a + b) / k)
    assert vehicle.Bicycle(m, iz, a, b, c, c, critical * 0.98).stable()
    assert not vehicle.Bicycle(m, iz, a, b, c, c, critical * 1.02).stable()


def test_step_steer_settles_on_the_linear_gain(base):
    s = edit(base, steering__ackermann=0.0, tire__camber_shift=0.0, rear__static_toe=0.0)
    car = vehicle.Car(s)
    r = vehicle.step_steer(car, 12, 0.5)
    assert r["final_yaw"] == pytest.approx(0.5 * vehicle.Bicycle.of(car, 12).yaw_gain(), rel=0.12)
    assert 0.01 < r["rise"] < 0.5


def test_skidpad_and_slalom_are_physical(base):
    car = vehicle.Car(base)
    r = vehicle.skidpad(car)
    assert r["time"] == pytest.approx(2 * math.pi * 9.125 / math.sqrt(r["ay"] * 9.81 * 9.125), rel=1e-6)
    assert 4.5 < r["time"] < 5.8
    assert vehicle.slalom(car, 14)["speed"] > vehicle.slalom(car, 10)["speed"]


def fixed(lat=15.0, drive=10.0, brake=15.0):
    return lapsim.Limits(lambda v: lat, lambda v: drive, lambda v: brake, lambda v: 0.0)


def test_constant_acceleration_time():
    t = lapsim.from_segments([(75, 0)], ds=0.05, closed=False)
    r = lapsim.simulate(t, fixed(), start=0.0, vmax=100)
    assert r["time"] == pytest.approx(math.sqrt(2 * 75 / 10), rel=0.01)
    assert r["vmax"] == pytest.approx(math.sqrt(2 * 10 * 75), rel=0.01)


def test_circle_lap_time_and_limits():
    radius = 20
    a = np.linspace(0, 2 * math.pi, 120)
    t = lapsim.from_xy(radius * np.cos(a), radius * np.sin(a))
    r = lapsim.simulate(t, fixed(), vmax=100)
    assert r["time"] == pytest.approx(2 * math.pi * radius / math.sqrt(15 * radius), rel=0.01)


def test_lap_never_exceeds_the_friction_ellipse(base):
    t = lapsim.load_track(lapsim.DATA / "autocross.csv")
    r = lapsim.simulate(t, fixed())
    assert np.all((r["ay"] / 15) ** 2 <= 1 + 1e-6)
    use = (r["ay"][:-1] / 15) ** 2 + (np.minimum(r["ax"][:-1], 0) / 15) ** 2
    assert np.percentile(use, 98) < 1.1
    assert r["v"][0] == pytest.approx(r["v"][-1], abs=0.2)


def test_lighter_and_stronger_car_is_faster(base):
    ref = lapsim.event(base, "autocross")["time"]
    assert lapsim.event(setups.change(base, "mass", 240), "autocross")["time"] < ref
    assert lapsim.event(setups.change(base, "power_kw", 80), "acceleration")["time"] < lapsim.event(base, "acceleration")["time"]
    e = lapsim.event(base, "endurance")
    assert e["distance"] == pytest.approx(22000, rel=0.05) and e["energy_kwh"] > 1


@pytest.mark.parametrize("text", ["", "length_m,radius_m\n", "a,b\n1,2\n", "length_m,radius_m\n10,x\n", "length_m,radius_m\n-5,0\n1,1\n"])
def test_bad_tracks_are_refused(tmp_path, text):
    p = tmp_path / "t.csv"
    p.write_text(text)
    with pytest.raises(setups.SetupError):
        lapsim.load_track(p)


def test_setup_file_round_trip_and_refusals(base, tmp_path):
    setups.save(setups.change(base, "mass", 250), "../Trka 1", tmp_path)
    assert [p.name for p in (tmp_path / "setups").iterdir()] == ["trka-1.yaml"]
    assert setups.find("trka 1", tmp_path)["vehicle"]["mass"] == 250
    for bad in ("front: {lbj: [1, 2]}", "front: {magic: 1}", "vehicle: {mass: -1}", "vehicle: {mass: .nan}", "[1]",
                "!!python/object/apply:os.getcwd []"):
        p = tmp_path / "bad.yaml"
        p.write_text(bad)
        with pytest.raises(setups.SetupError):
            setups.load(p)
    with pytest.raises(setups.SetupError):
        setups.change(base, "caster", 90)


BROKEN = {
    "understeer": ("balance", lambda b: edit(b, vehicle__arb_front=1200, vehicle__arb_rear=0)),
    "oversteer": ("balance", lambda b: edit(b, vehicle__arb_front=0, vehicle__arb_rear=1800)),
    "bump_steer": ("bump_steer", lambda b: setups.change(b, "bump_steer", 0.02)),
    "scrub": ("scrub", lambda b: setups.change(b, "scrub", 60)),
    "ackermann": ("ackermann", lambda b: edit(b, steering__ackermann=180.0)),
    "heavy_steering": ("heavy_steering", lambda b: setups.change(setups.change(b, "caster", 9), "rack_per_rev", 150)),
    "roll_center": ("roll_center", lambda b: edit(b, front__uca_front=[110, 400, 240], front__uca_rear=[-130, 400, 240])),
    "camber": ("camber", lambda b: setups.change(b, "camber", 2.0)),
    "load_transfer": ("load_transfer", lambda b: edit(b, vehicle__arb_front=1200, vehicle__arb_rear=0)),
    "kickback": ("kickback", lambda b: setups.change(b, "scrub", 60)),
}


@pytest.mark.parametrize("case", BROKEN)
def test_scenario_finds_and_solves_the_problem(base, case):
    name, damage = BROKEN[case]
    bad = damage(base)
    r = scenarios.run(name, bad)
    assert r.problem and r.finding and r.advice
    again = scenarios.run(name, r.fixed)
    assert not again.problem, (r.before, r.after)
    if name == "balance":
        assert (r.before > 0) == (case == "understeer")


def test_default_setup_has_no_standard_problem(base):
    assert [r.key for r in scenarios.run_all(base) if r.problem] == []


def motec(path, scale=1.0, laps=3, sep=","):
    lines = ['"Format","MoTeC CSV File"', '"Venue","Test"', "", '"Time","Ground Speed","G Force Lat","Steering Angle","Lap Number"',
             '"s","km/h","G","deg",""', ""]
    t = 0.0
    for lap in range(1, laps + 1):
        for i in range(400):
            v = scale * (50 + 20 * math.sin(i / 400 * 2 * math.pi))
            ay = 1.2 * math.sin(i / 25)
            steer = 4.5 * (math.degrees(1.55 * abs(ay) * 9.81 / (v / 3.6) ** 2) + 0.8 * abs(ay))
            lines.append(",".join(f"{q:.4f}" for q in (t, v, ay, steer, lap)))
            t += 0.1 / scale
    text = "\n".join(lines)
    path.write_text(text if sep == "," else text.replace(",", ";").replace(".", ","), encoding="utf-8")
    return path


def test_log_import_laps_and_gradient(tmp_path):
    s = logs.summary(logs.load(motec(tmp_path / "a.csv")))
    assert len(s["laps"]) == 3 and s["best"] == pytest.approx(40, abs=0.2)
    assert s["vmax"] == pytest.approx(70, abs=0.1)
    assert s["gradient"] == pytest.approx(0.8, abs=0.02)
    other = logs.summary(logs.load(motec(tmp_path / "b.csv", sep=";")))
    assert other["best"] == pytest.approx(s["best"])


def test_log_report_compares_setups(tmp_path):
    a = logs.summary(logs.load(motec(tmp_path / "a.csv")))
    b = logs.summary(logs.load(motec(tmp_path / "b.csv", 1.05)))
    r = logs.report(a, b, tmp_path / "out")
    assert "b je brži" in r["verdict"] and r["delta"]["delta"][-1] == pytest.approx(b["best"] - a["best"], abs=0.2)
    assert r["path"].is_file() and len(r["charts"]) == 2 and all(p.stat().st_size > 5000 for p in r["charts"])


def test_unusable_log_is_refused(tmp_path):
    p = tmp_path / "x.csv"
    p.write_text("a,b\n1,2\n3,4\n5,6\n")
    with pytest.raises(setups.SetupError):
        logs.load(p)


@pytest.mark.parametrize("text,want", [
    ("simuliraj skidpad sa Ackermannom 60 posto", {"op": "event", "event": "skidpad", "with": {"ackermann": 60}}),
    ("Simuliraj skidpad sa akermanom šezdeset posto", {"op": "event", "event": "skidpad", "with": {"ackermann": 60}}),
    ("pokaži bump steer za ovaj setup", {"op": "scenario", "scenario": "bump_steer"}),
    ("uporedi setup A i B", {"op": "compare", "a": "a", "b": "b"}),
    ("uporedi setup A sa setupom B", {"op": "compare", "a": "a", "b": "b"}),
    ("povećaj caster na 6 stepeni", {"op": "change", "key": "caster", "value": 6, "relative": False, "axle": "front"}),
    ("smanji camber za 0,5 stepeni", {"op": "change", "key": "camber", "value": -0.5, "relative": True, "axle": "front"}),
    ("postavi zadnji camber na minus 2", {"op": "change", "key": "camber", "value": -2, "relative": False, "axle": "rear"}),
    ("zašto je težak volan", {"op": "scenario", "scenario": "heavy_steering"}),
    ("proveri setup", {"op": "check"}), ("prikaži ovešenje", {"op": "view", "view": "suspension"}),
    ("sačuvaj setup kao A", {"op": "save", "name": "a"}), ("primeni predlog", {"op": "apply"})])
def test_spoken_commands(text, want):
    assert voice.parse(text) == want


def test_desk_changes_compares_and_undoes(tmp_path):
    shown = []
    d = Desk(shown.append, tmp_path)
    assert "sada 6 deg" in d.command("povećaj caster na 6 stepeni")
    assert setups.get(d.setup, "caster") == pytest.approx(6)
    d.command("sačuvaj setup kao A")
    d.command("postavi masu na 250")
    d.command("sačuvaj setup kao B")
    assert "Brži je b" in d.command("uporedi setup A i B")
    d.command("vrati izmenu")
    assert d.setup["vehicle"]["mass"] == 285
    assert d.command("povećaj caster na 80 stepeni").startswith("Ne može")
    assert "Nema predloga" in d.command("primeni predlog")
    d.command("postavi scrub na 60")
    assert "primeni predlog" in d.command("proveri scrub radius")
    d.command("primeni predlog")
    assert setups.get(d.setup, "scrub") == pytest.approx(20, abs=0.1)
    assert shown[-1]["scene"]["axles"]["front"]["travel"]


def test_spoken_skidpad_reaches_the_hud(monkeypatch):
    from core import lab
    from core.formula import desk as desks
    from gui import web_hud
    from plugins import formula

    docs = []
    monkeypatch.setattr(desks, "_DESK", None)
    monkeypatch.setattr(lab, "_endpoint", lambda: {"port": 0, "key": ""})
    monkeypatch.setattr(web_hud, "show_doc", lambda title, **k: docs.append((title, k)))
    said = formula.run({"action": "command", "text": "simuliraj skidpad sa Ackermannom 60 posto"})
    assert said.startswith("Skidpad:") and "Ackermann 60 %" in said
    assert docs[0][0].endswith("Skidpad") and "iframe" in docs[0][1]["html"]
    assert lab.current()["kind"] == "formula"
    lab.close()


def test_a_pinched_hand_turns_the_formula_view_only_while_it_is_open(monkeypatch):
    from core import gesture_modes, lab
    from tests.pinch_sim import feed_run
    from tests.test_gesture_modes import hand

    monkeypatch.setattr(lab, "_endpoint", lambda: {"port": 0, "key": ""})
    r = gesture_modes.Router(model=lab.hand, model_open=lab.viewing, mode="hud", sticky=True)

    def fist(x):
        return [(hand(cx=x), "Closed_Fist", 0.9, "Right")]

    sid = lab.open_lab("formula", {})["id"]
    assert not r.holds_model()
    lab.state(sid)
    for i in range(30):
        r.feed(fist(0.3 + i * 0.01), i / 15)
    assert lab.state(sid)["view"][0] == 0
    t = feed_run(r, [hand(cx=0.3)] * 3, 2.0)
    t = feed_run(r, [hand(cx=0.3, pinch=True)] * 4, t)
    for i in range(30):
        r.feed([(hand(cx=0.3 + i * 0.01, pinch=True), "None", 0.0, "Right")], t + i / 15)
    assert lab.state(sid)["view"][0] > 0.15
    for i in range(10):
        r.feed([fist(0.4 - i * 0.01)[0], fist(0.6 + i * 0.01)[0]], 6 + i / 15)
    assert lab.state(sid)["view"][2] > 0.3
    lab.close()
    assert not r.holds_model()


def test_compare_missing_setup_answers_in_serbian_and_offers_saved(tmp_path):
    d = Desk(lambda x: None, tmp_path)
    said = d.command("uporedi setup A i B")
    assert said.startswith("Ne može: ne postoji setup 'a'")
    assert "nema sačuvanih setupova" in said and "there is no" not in said
    d.command("sačuvaj setup kao Šasija")
    d.command("sačuvaj setup kao B")
    said = d.command("uporedi setup A i B")
    assert "sačuvani setupovi: b, sasija" in said and "default" in said


@pytest.mark.parametrize("text", ["Uporedi SETUP Šasija i B", "poredi setupe sasija sa b", "UPOREDI setup šasija i b"])
def test_compare_is_case_and_diacritic_insensitive(tmp_path, text):
    d = Desk(lambda x: None, tmp_path)
    d.command("sačuvaj setup kao Šasija")
    d.command("sačuvaj setup kao B")
    assert d.command(text).startswith(("Setupovi su praktično jednaki", "Brži je"))

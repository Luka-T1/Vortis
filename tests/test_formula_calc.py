import math

import pytest

from core.formula import calc, calc_chassis, limits, report, setup as setups, steering
from core.formula.calc_chassis import ride_freq, ride_rate, spring_for_freq
from core.formula.calc_roll import arb_for_share, kphi_arb, kphi_spring, roll_gradient
from core.formula.calc_steer import hardpoint_angles
from core.formula.vehicle import Car, G

pytestmark = pytest.mark.formula


@pytest.fixture(scope="module")
def base():
    return setups.load()


def val(res, key):
    return res.value(key)


def test_springs_hand_case_rigid_tire():
    kr = ride_rate(50, 1.0, 1e9)[1]
    assert ride_freq(kr, 50) == pytest.approx(math.sqrt(1000) / (2 * math.pi), rel=1e-6)
    assert ride_freq(kr, 50) == pytest.approx(5.0329, abs=1e-3)


def test_springs_tire_in_series_hand_case():
    kw, kr = ride_rate(40, 0.8, 100)
    assert kw == pytest.approx(25.6)
    assert kr == pytest.approx(25.6 * 100 / 125.6)
    assert ride_rate(50, 0.8, 32)[1] == pytest.approx(16.0)


def test_springs_default_setup_hand_numbers(base):
    r = calc.run("opruge", base)
    mr = next(v.value for v in r.inputs if v.key == "mr_f")
    kw = 40 * mr * mr
    kr = kw * 110 / (kw + 110)
    ms = 285 * 0.48 / 2 - 10
    assert val(r, "f_f") == pytest.approx(math.sqrt(kr * 1000 / ms) / (2 * math.pi), rel=1e-9)
    assert val(r, "f_f") == pytest.approx(3.2585, abs=1e-3)
    assert r.reliable and not r.reasons


def test_doubling_spring_scales_frequency_by_sqrt2_with_rigid_tire():
    for ms in (30.0, 58.4, 90.0):
        a = ride_freq(ride_rate(35, 0.9, 1e12)[1], ms)
        b = ride_freq(ride_rate(70, 0.9, 1e12)[1], ms)
        assert b / a == pytest.approx(math.sqrt(2), rel=1e-6)


def test_spring_inverse_returns_the_input(base):
    for f in (2.0, 3.0, 3.8):
        ks = spring_for_freq(f, 58.4, 110, 0.887)
        assert ride_freq(ride_rate(ks, 0.887, 110)[1], 58.4) == pytest.approx(f, rel=1e-9)
    r = calc.run("opruge", base, {"tf_f": 3.0, "tf_r": 3.4})
    back = calc.run("opruge", base, {"ks_f": val(r, "ks_need_f"), "ks_r": val(r, "ks_need_r")})
    assert val(back, "f_f") == pytest.approx(3.0, rel=1e-9)
    assert val(back, "f_r") == pytest.approx(3.4, rel=1e-9)


def test_unreachable_target_frequency_is_unreliable(base):
    r = calc.run("opruge", base, {"tf_f": 15.0})
    assert not r.reliable and "nedostižna" in " ".join(r.reasons)


def test_dampers_hand_case_and_inverse(base):
    assert calc_chassis.crit_damping(20, 50) == pytest.approx(2000.0)
    r = calc.run("amortizeri", base)
    assert val(r, "c_crit_f") == pytest.approx(2391.3, abs=0.1)
    assert val(r, "c_damp_f") == pytest.approx(0.65 * 2391.29 / 0.8872 ** 2, rel=2e-4)
    back = calc.run("amortizeri", base, {"c_f": val(r, "c_damp_f"), "c_r": val(r, "c_damp_r")})
    assert val(back, "zeta_now_f") == pytest.approx(0.65, rel=1e-9)
    assert val(back, "zeta_now_r") == pytest.approx(0.65, rel=1e-9)


def test_roll_stiffness_hand_cases():
    assert kphi_spring(20, 1.2) == pytest.approx(14400.0)
    assert kphi_arb(100) == pytest.approx(5729.58, abs=0.01)
    assert roll_gradient(300, 0.30, 0.05, 40000) == pytest.approx(1.0738, abs=1e-3)
    assert arb_for_share(0.6, 20000, 14400) == pytest.approx(272.27, abs=0.01)


def test_roll_default_matches_vehicle_model_and_split(base):
    r = calc.run("stabilizator", base)
    car = Car(base)
    assert val(r, "grad") == pytest.approx(math.degrees(car.roll_angle(G)), rel=1e-9)
    assert val(r, "k_f") == pytest.approx(car.kroll[0], rel=1e-9)
    assert val(r, "share") == pytest.approx(car.kroll[0] / sum(car.kroll), rel=1e-9)
    assert val(r, "ka_f") == pytest.approx(200 * 57.29578, rel=1e-6)
    assert val(r, "dfz_f") + val(r, "dfz_r") > 0 and r.reliable


def test_bar_for_target_split_returns_the_input(base):
    r = calc.run("stabilizator", base, {"target_share": 0.58})
    back = calc.run("stabilizator", base, {"arb_f": val(r, "arb_need")})
    assert val(back, "share") == pytest.approx(0.58, rel=1e-9)


def test_impossible_split_target_gives_note_not_value(base):
    r = calc.run("stabilizator", base, {"target_share": 0.3})
    assert r.reliable and not any(o.key == "arb_need" for o in r.outputs) and "ne može" in " ".join(r.notes)


def test_transfer_hand_cases(base):
    assert 300 * 1.2 * G * 0.30 / 1.2 == pytest.approx(882.9)
    assert 300 * 1.0 * G * 0.30 / 1.6 == pytest.approx(551.8125)
    r = calc.run("prenos", base, {"ay": 0, "ax": 0, "speed": 0})
    assert val(r, "fi") == pytest.approx(285 * G * 0.48 / 2, rel=1e-9)
    assert val(r, "ro") == pytest.approx(285 * G * 0.52 / 2, rel=1e-9)
    assert val(r, "lat_total") == 0


def test_wheel_loads_sum_to_weight_plus_downforce(base):
    car = Car(base)
    for ay, ax, speed in ((0.8, 0.0, 10.0), (1.2, 0.3, 12.0), (0.5, -0.4, 20.0), (0.0, 0.5, 5.0)):
        r = calc.run("prenos", base, {"ay": ay, "ax": ax, "speed": speed})
        total = sum(val(r, k) for k in ("fi", "fo", "ri", "ro"))
        assert total == pytest.approx(285 * G + car.downforce(speed), rel=1e-9)
        assert val(r, "lat_total") == pytest.approx(285 * ay * G * 0.285 / ((1.2106 + 1.1785) / 2), rel=2e-3)
        assert val(r, "long_total") == pytest.approx(285 * ax * G * 0.285 / 1.55, rel=1e-9)


def test_wheel_lift_makes_transfer_unreliable(base):
    r = calc.run("prenos", base, {"ay": 2.5})
    assert not r.reliable and "odiže" in " ".join(r.reasons)


def test_ackermann_hand_case_and_identity(base):
    ideal = steering.ideal_outer(20.0, 1600, 1200)
    assert ideal == pytest.approx(15.9563, abs=1e-3)
    assert 1 / math.tan(math.radians(ideal)) - 1 / math.tan(math.radians(20)) == pytest.approx(0.75, rel=1e-9)
    r = calc.run("ackermann", base)
    assert val(r, "cot_gap") == pytest.approx(val(r, "t_over_l"), rel=1e-9)
    assert val(r, "pct") == pytest.approx(steering.geometric_ackermann(base), abs=0.5)
    assert any("Preporuka" in n for n in r.notes)


def test_rack_hand_cases(base):
    r = calc.run("letva", base)
    assert val(r, "lock_turns") == pytest.approx(2 * 32 / 85, rel=1e-9)
    assert 21.25 / 85 * 360 == pytest.approx(90.0)
    assert val(r, "mean") == pytest.approx(math.degrees(math.atan(1.55 / 9.125)), rel=1e-9)
    assert val(r, "wheel_deg") == pytest.approx(val(r, "rack_need") / 85 * 360, rel=1e-9)
    tight = calc.run("letva", base, {"radius": 1.6})
    assert any("hoda letve" in f for f in tight.findings)


def test_wheel_force_hand_case_and_default(base):
    zero = steering.effort(base, 0.0, (0, 0, 0, 0), (0, 0, 0, 0))
    assert zero["hand_force"] == pytest.approx(0.4 / 0.125, rel=1e-9)
    r = calc.run("volan", base)
    assert r.reliable and 0 < val(r, "hand") < 200
    assert val(r, "torque") == pytest.approx(val(r, "hand") * 0.125, rel=1e-9)


def test_geometry_matches_hardpoint_trigonometry(base):
    assert math.degrees(math.atan(14 / 168)) == pytest.approx(4.7636, abs=1e-3)
    assert math.degrees(math.atan(20 / 168)) == pytest.approx(6.7890, abs=1e-3)
    r = calc.run("geometrija", base)
    assert val(r, "caster_f") == pytest.approx(4.7636, abs=0.01)
    assert val(r, "kp_f") == pytest.approx(6.789, abs=0.01)
    assert r.reliable


def test_settings_read_back_and_follow_hardpoints(base):
    r = calc.run("podesavanje", base, {"camber_f": -2.5, "caster_f": 5.5, "toe_f": 0.1})
    assert r.reliable
    assert val(r, "camber_f") == pytest.approx(-2.5, abs=0.02)
    assert val(r, "caster_f") == pytest.approx(5.5, abs=0.02)
    changed = setups.change(setups.change(base, "caster", 5.5, "front"), "camber", -2.5, "front")
    assert hardpoint_angles(changed, "front")[0] == pytest.approx(5.5, abs=0.02)


def test_skidpad_decomposition_identity_and_limit_oversteer(base):
    r = calc.run("skidpad", base)
    assert r.reliable
    for tag in ("p", "l"):
        assert abs(val(r, "steer_" + tag) - (val(r, "lr") + val(r, "slip_f_" + tag) - val(r, "slip_r_" + tag))) < 0.1
    assert val(r, "lr") == pytest.approx(math.degrees(1.55 / 9.125), rel=1e-9)
    assert val(r, "steer_p") == pytest.approx(9.7, abs=0.1)
    assert val(r, "steer_l") == pytest.approx(7.7, abs=0.1)
    assert val(r, "diff_l") == pytest.approx(-2.05, abs=0.05)
    assert "preupravljanje na granici" in r.said and "nije greška" in r.said


def test_origins_default_is_assumption_override_is_entered_changed_setup_is_from_setup(base):
    r = calc.run("opruge", base, {"ks_f": 45})
    org = {v.key: v.origin for v in r.inputs}
    assert org["ks_f"] == "uneto" and org["ks_r"] == "pretpostavka" and org["kt"] == "pretpostavka" and org["mu_f"] == "pretpostavka"
    mine = setups.change(base, "spring_front", 52)
    assert {v.key: v.origin for v in calc.run("opruge", mine).inputs}["ks_f"] == "iz setupa"


def test_bad_inputs_are_unreliable_and_every_text_and_card_says_so(base):
    for bad in ({"ks_f": -5}, {"mu_f": 79}, {"nema": 1}, {"kt": 0}):
        r = calc.run("opruge", base, bad)
        assert not r.reliable and r.reasons
        assert "ezultat nije pouzdan" in r.summary()
        assert all("nije pouzdan" in c[0].lower() for c in r.cards())
        assert "ezultat nije pouzdan" in r.explain()


def test_wrong_code_is_caught_by_analytic_selfcheck(base, monkeypatch):
    monkeypatch.setattr(calc_chassis, "ride_freq", lambda kr, ms: 1.0)
    r = calc.run("opruge", base)
    assert not r.reliable and any("analitički slučaj" in x for x in r.reasons)


def test_selfcheck_runs_on_every_calculation_and_default_is_reliable(base):
    for r in calc.run_all(base):
        assert r.reliable, (r.id, r.reasons)
        assert len(r.checks) >= 3 and any(label.startswith("analitički slučaj") for label, _ in r.checks)


def test_registry_has_required_fields_without_invented_citations():
    assert set(calc.REGISTRY) >= {"opruge", "amortizeri", "stabilizator", "prenos", "ackermann", "letva", "volan", "geometrija", "podesavanje", "skidpad"}
    for c in calc.REGISTRY.values():
        assert c.title and c.formula and c.what and c.why and c.up and c.down
        assert any(name in c.reference for name in ("Milliken", "Gillespie", "Dixon"))
        assert "str." not in c.reference and "primer" not in c.reference.lower()
        assert all(i.origin if hasattr(i, "origin") else True for i in c.inputs)


def test_every_result_output_has_range_or_explicit_none(base):
    for r in calc.run_all(base):
        for o in r.outputs:
            assert o.range_text and o.status in ("u opsegu", "ispod opsega", "iznad opsega", "nema opsega")


def test_limits_have_sources_values_and_user_override(tmp_path, base):
    lim = limits.load(tmp_path)
    assert lim["heavy_steering"].hi == 100 and lim["kickback"].hi == 50 and lim["bump_steer"].hi == 0.006
    assert all(l.source == "iskustvena vrednost, proveriti" for l in lim.values())
    (tmp_path / "limits.yaml").write_text("heavy_steering:\n  max: 80\n", encoding="utf-8")
    mine = limits.load(tmp_path)
    assert mine["heavy_steering"].hi == 80 and "korisnička" in mine["heavy_steering"].source
    r = calc.run("volan", base, home=tmp_path)
    assert any("Najveća sila ruke u krivini" in f for f in r.findings)
    assert calc.run("volan", base, home=tmp_path.parent / "none").findings == []


def test_default_setup_failing_limits_are_reported_not_tuned(base):
    failed = calc.failed_limits(base)
    assert len(failed) == 1 and "Odnos zadnja/prednja = 0.975" in failed[0]


def test_export_markdown_and_pdf_with_diacritics(tmp_path, base):
    res = calc.run("skidpad", base)
    made = report.export(res, tmp_path)
    md = made["md"].read_text(encoding="utf-8")
    assert "Formula" in md and "Poreklo" in md and "Šta je" in md and "preupravljanje" in md and "čž"[0] in md
    raw = made["pdf"].read_bytes()
    assert raw.startswith(b"%PDF") and b"DejaVuSans" in raw and made["pages"] >= 1


def test_unreliable_export_carries_the_banner(tmp_path, base):
    res = calc.run("opruge", base, {"ks_f": -1})
    md = report.export(res, tmp_path)["md"].read_text(encoding="utf-8")
    assert "REZULTAT NIJE POUZDAN" in md


def test_setup_sheet_is_one_page_with_origin(tmp_path, base):
    made = report.export_sheet(base, tmp_path)
    assert made["pages"] == 1
    md = made["md"].read_text(encoding="utf-8")
    assert "pretpostavka" in md and "Setup sheet" in md and "Granice koje setup ne ispunjava" in md

import pytest

from core.formula import calc, report, setup as setups, voice
from core.formula.calc_base import Result
from core.formula.desk import Desk
from core.formula.wizard import parse_answer


@pytest.mark.parametrize("said, value", [
    ("minus 1", (-1.0, "")), ("minus 1,5 g", (-1.5, "g")), ("recimo minus 2 stepena", (-2.0, "deg")),
    ("-1", (-1.0, "")), ("1,5", (1.5, "")), ("minus je znak, 3", (3.0, ""))])
def test_a_spoken_minus_keeps_its_sign(said, value):
    assert parse_answer(said) == value


@pytest.mark.parametrize("said, key, factor", [
    ("povećaj prednju oprugu za 10 posto", "spring_front", 1.1), ("povećaj prednju oprugu za 10%", "spring_front", 1.1),
    ("smanji zadnju oprugu za 20 procenata", "spring_rear", 0.8), ("povećaj masu za deset posto", "mass", 1.1)])
def test_percent_changes_are_relative_to_the_value(tmp_path, said, key, factor):
    desk = Desk(home=tmp_path)
    before = setups.get(desk.setup, key, "front")
    desk.do(voice.parse(said))
    assert setups.get(desk.setup, key, "front") == pytest.approx(before * factor)


def test_changes_in_units_and_in_percentage_points_stay_as_they_were(tmp_path):
    desk = Desk(home=tmp_path)
    before = desk.setup["vehicle"]["spring_front"]
    desk.do(voice.parse("povećaj prednju oprugu za 10"))
    assert desk.setup["vehicle"]["spring_front"] == pytest.approx(before + 10)
    assert "percent" not in voice.parse("povećaj Ackermann za 10 posto")
    share = desk.setup["vehicle"]["front_weight"]
    desk.do(voice.parse("povećaj raspodelu težine za 2 posto"))
    assert desk.setup["vehicle"]["front_weight"] == pytest.approx(share + 0.02)


@pytest.mark.parametrize("said, label, shown", [("postavi caster na minus 1", "Caster", "-1"), ("postavi trap na 3", "Trap", "3"),
                                                ("postavi caster na minus 2", "Caster", "-2"), ("postavi trap na minus 4", "Trap", "-4")])
def test_the_sheet_covers_every_setup_that_can_be_set(tmp_path, said, label, shown):
    desk = Desk(home=tmp_path)
    desk.do(voice.parse(said))
    assert desk.do({"op": "sheet"}).startswith("Setup sheet za")
    rows = report.sheet_rows(desk.setup, tmp_path)
    assert [r[2] for r in rows if r[0] == "Geometrija napred" and r[1] == label] == [shown]


@pytest.mark.parametrize("key", ["caster", "toe", "camber"])
def test_the_settings_calculation_accepts_the_whole_setup_range(key):
    spec = {i.key: i for i in calc.REGISTRY["podesavanje"].inputs}
    lo, hi = setups.LIMITS[key]
    for axle in "fr":
        assert spec[f"{key}_{axle}"].lo <= lo and spec[f"{key}_{axle}"].hi >= hi


def test_a_missing_result_is_a_dash_in_the_sheet(tmp_path, monkeypatch):
    real = calc.REGISTRY["podesavanje"].run
    monkeypatch.setattr(calc.REGISTRY["podesavanje"], "run", lambda *a: real(setups.load(), {"caster_f": 99.0}))
    rows = report.sheet_rows(setups.load(), tmp_path)
    assert {r[2] for r in rows if r[1] in ("Camber", "Trap")} == {"—"}
    assert Result.value(real(setups.load(), {"caster_f": 99.0}), "camber_f") is None


def test_steering_advice_agrees_with_the_formulas():
    base = setups.load()
    more = setups.change(base, "rack_per_rev", base["steering"]["rack_per_rev"] * 1.2)
    rack, wheel = calc.REGISTRY["letva"], calc.REGISTRY["volan"]
    assert rack.run(more).value("wheel_deg") < rack.run(base).value("wheel_deg")
    assert wheel.run(more).value("hand") > wheel.run(base).value("hand")
    assert "direktan" in rack.up and "veća sila" in rack.up
    assert "sporiji" in rack.down and "manja sila" in rack.down
    assert "veći hod letve" in wheel.up and "manji hod" in wheel.down

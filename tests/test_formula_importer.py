import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.formula import setup as setups, tire
from core.formula.desk import Desk
from core.formula.setup import POINTS, ROD_POINTS

pytestmark = pytest.mark.formula


def write(home, name, text):
    (home / "import").mkdir(exist_ok=True)
    (home / "import" / name).write_text(text, encoding="utf-8")


def points(scale=1.0, skip=()):
    base = setups.load()
    rows = ["axle;point;x;y;z"]
    for axle in ("front", "rear"):
        for p in POINTS + ROD_POINTS:
            if p not in skip:
                x, y, z = base[axle][p]
                if axle == "front" and p == "lbj":
                    x += 3
                rows.append(f"{axle};{p};" + ";".join(str(v * scale).replace(".", ",") for v in (x, y, z)))
    return "\n".join(rows)


def test_points_reach_the_setup_and_can_be_undone(tmp_path):
    write(tmp_path, "hardpoints.csv", points())
    d = Desk(home=tmp_path)
    before = list(d.setup["front"]["lbj"])
    assert "Uvezeno tačaka: 30" in d.command("uvezi tačke iz Inventora")
    assert d.setup["front"]["lbj"] == before
    d.command("primeni predlog")
    assert d.setup["front"]["lbj"][0] == before[0] + 3
    d.command("vrati")
    assert d.setup["front"]["lbj"] == before


def test_missing_points_are_named_as_assumptions(tmp_path):
    write(tmp_path, "hardpoints.csv", points(skip=("tie_in",)))
    said = Desk(home=tmp_path).command("uvezi tačke")
    assert "pretpostavka" in said and "front tie_in" in said and "rear tie_in" in said


def test_centimetres_are_refused(tmp_path):
    write(tmp_path, "hardpoints.csv", points(scale=0.1))
    d = Desk(home=tmp_path)
    assert "milimetri" in d.command("uvezi tačke")
    assert d.setup == setups.load()


def test_missing_file_is_reported(tmp_path):
    assert "nema fajla" in Desk(home=tmp_path).command("uvezi gume")


def sweep(sign=1.0, noise=0.0, loads=(400, 700, 1000, 1300)):
    real = {**setups.load()["tire"], "mu_y": 2.2, "load_sens_y": 0.2, "c_y": 1.45, "k_y1": 45, "k_y2": 2.4}
    rng = np.random.default_rng(7)
    rows = ["SA,FZ,FY,IA"]
    for f in loads:
        for a in np.linspace(-12, 12, 60):
            fy = tire.lateral({**real, "camber_shift": 0, "camber_loss": 0}, a, f)
            rows.append(f"{a:.4f},{-f},{sign * fy + rng.normal(0, noise):.3f},0")
    return real, "\n".join(rows)


@pytest.mark.parametrize("sign", [1.0, -1.0])
def test_fit_recovers_a_known_tire_in_both_sign_conventions(tmp_path, sign):
    real, text = sweep(sign, noise=15)
    write(tmp_path, "tires.csv", text)
    d = Desk(home=tmp_path)
    assert "Fit bočne sile iz 240 redova" in d.command("uvezi podatke o gumama")
    for f in (450, 900, 1250):
        assert tire.mu(d.setup["tire"], f) == pytest.approx(tire.mu(real, f), rel=0.03)
        assert tire.cornering_stiffness(d.setup["tire"], f) == pytest.approx(tire.cornering_stiffness(real, f), rel=0.06)


def test_single_load_and_noise_are_refused(tmp_path):
    d = Desk(home=tmp_path)
    write(tmp_path, "tires.csv", sweep(loads=(700,))[1])
    assert "opterećenje" in d.command("uvezi gume")
    write(tmp_path, "tires.csv", sweep(noise=4000)[1])
    assert "nije pouzdan" in d.command("uvezi gume")
    assert d.setup == setups.load()

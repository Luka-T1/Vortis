import copy
import csv
import math

import pytest

from core.formula import parts, setup as setups
from core.formula.desk import Desk
from core.formula.setup import POINTS, ROD_POINTS

pytestmark = pytest.mark.formula


def import_file(home, **moved):
    base = setups.load()
    rows = ["axle;point;x;y;z"]
    for axle in ("front", "rear"):
        for p in POINTS + ROD_POINTS:
            xyz = moved.get(f"{axle}_{p}", base[axle][p])
            rows.append(f"{axle};{p};" + ";".join(str(v).replace(".", ",") for v in xyz))
    (home / "import").mkdir(exist_ok=True)
    (home / "import" / "hardpoints.csv").write_text("\n".join(rows), encoding="utf-8")


def test_front_upright_and_tie_rod_lengths_come_from_the_hardpoints():
    rows = {r["id"]: r for r in parts.bill(setups.load())}
    assert rows["front_upright"]["length"] == pytest.approx(math.sqrt(14**2 + 20**2 + 168**2), abs=0.01)
    assert rows["front_tie"]["length"] == pytest.approx(math.sqrt(4**2 + 348**2 + 12**2), abs=0.01)
    assert rows["front_upright"]["qty"] == 2 and rows["rack"]["length"] == 470.0
    assert len(rows) == 17


def test_imported_points_wait_for_the_users_yes(tmp_path):
    d = Desk(home=tmp_path)
    import_file(tmp_path, front_ubj=[-6.0, 550.0, 290.0])
    before = copy.deepcopy(d.setup)
    said = d.command("uvezi tačke iz Inventora")
    assert "Setup još nije promenjen" in said and d.setup == before
    changed = parts.changed_parts(d.setup, d.proposal)
    assert {r["id"] for r in changed} == {"front_upright", "front_uca_front_leg", "front_uca_rear_leg"}
    d.command("primeni predlog")
    assert d.setup["front"]["ubj"][2] == 290.0
    d.command("vrati")
    assert d.setup == before


def test_same_points_leave_nothing_to_confirm(tmp_path):
    d = Desk(home=tmp_path)
    import_file(tmp_path)
    assert "Nijedna tačka se ne razlikuje" in d.command("uvezi tačke")
    assert not d.proposal


def test_parts_list_follows_the_setup_and_is_exported(tmp_path):
    d = Desk(home=tmp_path)
    assert "17 stavki, 33 komada" in d.command("popis delova")
    said = d.command("izvezi popis delova")
    path = next((tmp_path / "export").glob("delovi-*.csv"))
    assert path.name in said
    rows = list(csv.reader(path.open(encoding="utf-8-sig"), delimiter=";"))
    assert len(rows) == 18 and rows[0][0] == "Oznaka"

import pytest
from openpyxl import load_workbook

from core.doctools import write_xlsx

ROWS = [["Mesec", "Hrana", "Prevoz"], ["Jan", 210, 60], ["Feb", 190, 75], ["Mar", 230, 58]]


@pytest.mark.parametrize("kind", ["bar", "line", "pie", "scatter"])
def test_sheet_gets_a_chart_beside_the_table(tmp_path, kind):
    out = write_xlsx({"sheets": [{"name": "T", "rows": ROWS, "totals": True,
                                  "chart": {"type": kind, "title": "Troskovi", "x": 1, "y": [2, 3]}}]},
                     tmp_path / "t.xlsx")
    ws = load_workbook(out)["T"]
    assert len(ws._charts) == 1
    assert ws["B5"].value == "=SUM(B2:B4)"


def test_no_chart_unless_asked(tmp_path):
    out = write_xlsx({"sheets": [{"name": "T", "rows": ROWS}]}, tmp_path / "t.xlsx")
    assert load_workbook(out)["T"]._charts == []

import pytest

from core.operate import tools


@pytest.mark.parametrize("command", [
    "Get-ChildItem C:\\Users",
    "gci -Recurse | Select-Object -First 5",
    "git status",
    "git log --oneline",
    "Get-Content notes.txt | Select-String budget",
])
def test_read_only_commands_run_directly(command):
    assert tools.is_read_only(command)


@pytest.mark.parametrize("command", [
    "Remove-Item C:\\x -Recurse",
    "Get-ChildItem; Remove-Item x",
    "Get-Content a > b",
    "git push origin main",
    "git branch -D feature",
    "Get-ChildItem | ForEach-Object { $_ }",
    "python script.py",
    "",
])
def test_changing_commands_are_not_read_only(command):
    assert not tools.is_read_only(command)


def test_query_escapes_quotes_and_wildcards():
    sql = tools.build_query(name="it's 100%_x")
    assert "it''s 100[%][_]x" in sql
    assert sql.startswith("SELECT TOP 15")


def test_query_combines_filters():
    sql = tools.build_query(name="spec", text="diffuser", extension=".PDF", days=7, limit=500)
    assert "TOP 50" in sql
    assert "System.FileExtension = '.pdf'" in sql
    assert "CONTAINS(*, '\"diffuser\"')" in sql
    assert "System.DateModified >=" in sql


def test_declarations_are_well_formed_and_handled():
    names = {d["name"] for d in tools.DECLARATIONS}
    assert names == set(tools.HANDLERS)
    for d in tools.DECLARATIONS:
        assert d["input_schema"]["type"] == "object"
        assert d["description"]


def test_unknown_tool():
    assert "Unknown tool" in tools.call("nope", {})

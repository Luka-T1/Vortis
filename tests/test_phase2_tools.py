import json

from core import doctools, first_steps, planner


def test_planner_splits_and_routes():
    steps = planner.heuristic("open spotify, then find my thermodynamics notes and summarise them; "
                              "also calculate the stress in the wing mount")
    assert [s["kind"] for s in steps] == ["quick", "operate", "deep"]
    assert steps[1]["text"].startswith("Find my thermodynamics notes")
    md = planner.markdown([dict(steps[0], status="done")])
    assert "[x] 1. Open spotify" in md


def test_planner_single_request_stays_whole():
    assert planner.heuristic("turn the volume up") == [{"text": "Turn the volume up", "kind": "quick"}]


def test_xlsx_with_live_totals(tmp_path):
    from openpyxl import load_workbook

    out = doctools.write_xlsx({"sheets": [{"name": "Nov", "totals": True, "number_format": "#,##0.00",
                                           "rows": [["Item", "Cost"], ["Rent", 400], ["Food", 215.5]]}]},
                              tmp_path / "a.xlsx")
    ws = load_workbook(out)["Nov"]
    assert ws["B4"].value == "=SUM(B2:B3)" and ws.freeze_panes == "A2" and ws["A1"].font.bold
    assert "Rent | 400" in doctools.inspect(out)


def test_docx_and_cli(tmp_path):
    spec = tmp_path / "s.json"
    spec.write_text(json.dumps({"title": "Report", "blocks": [{"h": "Results"}, {"p": "All good."},
                                                              {"bullets": ["a", "b"]},
                                                              {"table": [["k", "v"], ["x", 1]]}]}))
    assert doctools.main(["docx", str(spec), str(tmp_path / "r.docx")]) == 0
    text = doctools.inspect(tmp_path / "r.docx")
    assert "# Results" in text and "x | 1" in text


def test_first_steps_ticks_from_evidence(tmp_path, monkeypatch):
    monkeypatch.setattr(first_steps, "_routine_made", lambda base: False)
    monkeypatch.setattr(first_steps, "_tv_set", lambda: False)
    (tmp_path / "recall.db").write_text("")
    (tmp_path / "briefs").mkdir()
    (tmp_path / "briefs" / "2026-11-25.md").write_text("x")
    first_steps.mark("away", tmp_path / "first_steps.json")
    done = first_steps.evidence(tmp_path)
    assert done["talk"] and done["brief"] and done["away"] and not done["pomodoro"]
    assert first_steps.next_step(done)[0] == "Create a routine by voice"
    assert "- [x] Have a first conversation" in first_steps.checklist_markdown(done)


def test_dev_assist_resolves_projects(tmp_path):
    from plugins import dev_assist

    (tmp_path / "Demo").mkdir()
    (tmp_path / "Vortis-mark").mkdir()
    assert dev_assist.resolve("demo", tmp_path).name == "Demo"
    assert dev_assist.resolve("vortis mark", tmp_path).name == "Vortis-mark"
    assert dev_assist.resolve("nothing", tmp_path) is None
    assert "git status" in dev_assist.brief("run tests", tmp_path / "Demo")


def test_plugins_load_and_validate():
    from plugins import away_mode, capabilities, documents, plan_steps, pomodoro, voice_routine

    for mod in (away_mode, capabilities, documents, plan_steps, pomodoro, voice_routine):
        assert mod.PLUGIN["name"] and mod.PLUGIN["parameters"]["type"] == "OBJECT"
    assert "Need" in voice_routine.run({}) or "need" in voice_routine.run({})
    assert "core.doctools" in documents.brief("budget", "C:/x.xlsx")

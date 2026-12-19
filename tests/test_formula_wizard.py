import pytest

from core.formula import calc, voice
from core.formula.desk import Desk
from core.formula.wizard import convert, parse_answer

pytestmark = pytest.mark.formula


@pytest.fixture()
def desk(tmp_path):
    return Desk(home=tmp_path)


def finish(desk, answers):
    for a in answers:
        out = desk.command(a)
    return out


def test_voice_routes_wizard_topics():
    cases = {"pokreni wizard za opruge": "opruge", "pokreni wizard za amortizere": "amortizeri", "pokreni wizard za stabilizator": "stabilizator",
             "pokreni wizard za geometriju": "geometrija", "pokreni wizard za ackermann": "ackermann", "pokreni wizard za letvu": "letva",
             "pokreni wizard za silu na volanu": "volan", "pokreni wizard za prenos": "prenos", "pokreni wizard za podešavanje": "podesavanje",
             "pokreni wizard za setup sheet": "sheet"}
    for text, topic in cases.items():
        assert voice.parse(text) == {"op": "wizard", "topic": topic}
    assert voice.parse("prekini wizard") == {"op": "wizard_stop"}
    assert voice.parse("objasni mi") == {"op": "explain"}
    assert voice.parse("izvezi") == {"op": "export", "sheet": False}
    assert voice.parse("izvezi setup sheet")["sheet"] is True
    assert voice.parse("izračunaj opruge") == {"op": "calc", "id": "opruge"}


def test_wizard_words_are_not_captured_without_active_wizard(desk):
    for word in ("dalje", "nazad", "preskoči", "prekini"):
        assert voice.parse(word)["op"] == "unknown"
        assert "Ne razumem" in desk.command(word)
    assert not desk.wizard.active


def test_flow_dalje_nazad_preskoci_and_result(desk):
    first = desk.command("pokreni wizard za opruge")
    assert desk.wizard.active and "Pitanje 1 od" in first and "N/mm" in first and "Tipičan opseg" in first and "poreklo: pretpostavka" in first
    assert "Pitanje 2" in desk.command("dalje")
    assert "Pitanje 1" in desk.command("nazad")
    assert "Prvo pitanje" in desk.command("nazad") or "Pitanje 1" in desk.command("nazad")
    desk.command("50")
    desk.command("preskoči")
    steps = len(desk.wizard.steps)
    out = finish(desk, ["dalje"] * (steps - 2))
    assert not desk.wizard.active
    res = desk.last_result
    assert res.value("f_f") > 0 and "izvezi" in out and "ezultat nije pouzdan" not in out
    org = {v.key: v.origin for v in res.inputs}
    assert org["ks_f"] == "uneto" and org["ks_r"] == "pretpostavka (preskočeno)"
    assert "Preskočeno" in " ".join(res.notes)
    assert "dalje" not in desk.command("dalje") or "Ne razumem" in desk.command("dalje")


def test_spoken_number_and_unit_conversion(desk):
    desk.command("pokreni wizard za opruge")
    desk.command("pedeset")
    desk.command("dalje")
    desk.command("dalje")
    assert desk.wizard.values["ks_f"] == 50
    assert parse_answer("50000 N/m") == (50000.0, "n/m")
    assert convert(50000.0, "n/m", "N/mm") == pytest.approx(50.0)
    assert convert(2.0, "m", "mm") == pytest.approx(2000.0)
    assert convert(55.0, "%", "") == pytest.approx(0.55)
    assert parse_answer("trideset stepeni") == (30.0, "deg")
    assert parse_answer("21,5 mm") == (21.5, "mm")
    assert parse_answer("nešto") is None


def test_out_of_range_warns_and_asks_confirmation(desk):
    desk.command("pokreni wizard za opruge")
    warn = desk.command("5")
    assert "Upozorenje" in warn and "tipičnog opsega" in warn and "da ili ne" in warn
    assert "ks_f" not in desk.wizard.values
    assert "Pitanje 1" in desk.command("ne")
    desk.command("5")
    assert "Pitanje 2" in desk.command("da")
    assert desk.wizard.values["ks_f"] == 5


def test_impossible_answers_are_refused_with_reason(desk):
    desk.command("pokreni wizard za opruge")
    for bad in ("-5", "0", "5000"):
        out = desk.command(bad)
        assert "nije moguće" in out and "mora biti između" in out
        assert "ks_f" not in desk.wizard.values and desk.wizard.at == 0
    assert "ne odgovara" in desk.command("3 Hz")
    assert "Nisam čuo broj" in desk.command("možda")


def test_explain_inside_and_after_wizard(desk):
    desk.command("pokreni wizard za opruge")
    during = desk.command("objasni mi")
    assert "Šta radi ceo proračun" in during and desk.wizard.active
    desk.command("prekini wizard")
    assert not desk.wizard.active and "Nema proračuna" in desk.command("objasni mi")
    desk.command("izračunaj skidpad")
    after = desk.command("objasni mi")
    assert "Šta je:" in after and "Zašto je važno:" in after and "Ako poraste:" in after and "Ako opadne:" in after


def test_abort_wizard(desk):
    desk.command("pokreni wizard za stabilizator")
    assert desk.wizard.active
    assert desk.command("prekini wizard") == "Wizard je prekinut."
    assert not desk.wizard.active and desk.last["actions"] == []


def test_cards_carry_button_actions_while_active(desk):
    desk.command("pokreni wizard za amortizere")
    says = [a["say"] for a in desk.last["actions"]]
    assert {"dalje", "nazad", "preskoči", "objasni mi"} <= set(says)
    assert "prekini wizard" in says


def test_wizard_end_to_end_numbers_match_pure_calc(desk):
    desk.command("pokreni wizard za amortizere")
    out = desk.command("0.7")
    out = desk.command("0.7")
    finish(desk, ["dalje"] * 4)
    res = desk.last_result
    direct = calc.run("amortizeri", desk.setup, {"zeta_f": 0.7, "zeta_r": 0.7})
    assert res.value("c_damp_f") == pytest.approx(direct.value("c_damp_f"), rel=1e-12)
    assert res.value("c_damp_f") == pytest.approx(0.7 * 2391.29 / 0.8872 ** 2, rel=3e-4)


def test_export_from_wizard_and_after(desk):
    desk.command("pokreni wizard za letvu")
    desk.command("preskoči")
    said = desk.command("izvezi")
    assert "Izvezeno" in said
    files = sorted(p.name for p in (desk.home / "reports").iterdir())
    assert any(f.endswith(".md") for f in files) and any(f.endswith(".pdf") for f in files)
    assert desk.wizard.active


def test_setup_sheet_wizard_and_export(desk):
    out = desk.command("pokreni wizard za setup sheet")
    assert "Setup sheet" in out and "izvezi setup sheet" in out and not desk.wizard.active
    done = desk.command("izvezi")
    assert "(1 strana)" in done
    assert len(list((desk.home / "reports").glob("setup-sheet-*"))) == 2


def test_unreliable_result_is_flagged_in_wizard_text(desk):
    desk.command("pokreni wizard za opruge")
    steps = desk.wizard.steps
    at = next(i for i, s in enumerate(steps) if s.key == "mu_f")
    for _ in range(at):
        desk.command("dalje")
    desk.command("70")
    desk.command("da")
    out = finish(desk, ["dalje"] * (len(steps) - at - 1))
    assert "Rezultat nije pouzdan" in out and desk.last_result.reliable is False
    assert all("nije pouzdan" in c[0].lower() for c in desk.last["cards"])


def test_calc_command_shows_cards_and_summary(desk):
    out = desk.command("izračunaj ackermann")
    assert "Ackermann" in out and desk.last["cards"] and desk.last["title"].startswith("Ackermann")
    assert desk.last_result.id == "ackermann"


def test_only_offered_buttons_can_be_clicked(desk):
    desk.command("pokreni wizard za opruge")
    at = desk.wizard.at
    assert desk.click("sačuvaj setup kao A") == "" and desk.wizard.at == at
    desk.click("dalje")
    assert desk.wizard.at == at + 1
    desk.click("prekini wizard")
    assert not desk.wizard.active and desk.click("dalje") == ""


def test_out_of_range_offers_yes_and_no_buttons(desk):
    desk.command("pokreni wizard za opruge")
    while not desk.wizard.steps[desk.wizard.at].typ:
        desk.command("dalje")
    spec = desk.wizard.steps[desk.wizard.at]
    odd = (spec.typ[1] + spec.hi) / 2
    desk.command(f"{odd:g}")
    assert [a["say"] for a in desk.last["actions"]][:2] == ["da", "ne"]
    desk.click("da")
    assert desk.wizard.values[spec.key] == pytest.approx(odd, rel=1e-3)


def test_every_wizard_starts_from_a_button(desk):
    desk.command("prikaži vešanje")
    desk.click("pokreni wizard")
    offered = [a["say"] for a in desk.last["actions"]]
    assert len(offered) == 11
    for say in offered:
        desk.command("pokreni wizard")
        assert desk.click(say)
        assert desk.wizard.active or desk.last["title"] in ("Setup sheet", "Geometrija") or desk.last_result is not None
        if desk.wizard.active:
            desk.click("prekini wizard")


def test_design_report_names_every_calculation_and_assumption(desk):
    from core.formula import calc, report

    text = desk.command("design izveštaj")
    assert f"ima {len(calc.REGISTRY)} proračuna" in text
    data = report.design_data(desk.setup, desk.home)
    md = report.to_markdown(report.design_blocks(desk.setup, desk.home))
    for res in data["runs"]:
        assert f"## {res.title}" in md
    assert data["assumed"] and all(name in md for name, _, _ in data["assumed"])
    assert all(f in md for f in data["failed"])


def test_design_report_is_exported_by_its_button(desk):
    desk.command("design izveštaj")
    said = desk.click("izvezi design izveštaj")
    files = sorted(p.suffix for p in (desk.home / "reports").glob("design-*"))
    assert files == [".md", ".pdf"] and "izvezen" in said


def test_plain_export_after_the_design_report_exports_that_report(desk):
    desk.command("design izveštaj")
    desk.command("izvezi")
    assert list((desk.home / "reports").glob("design-*.pdf"))

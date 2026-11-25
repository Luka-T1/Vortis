from core import prefs_learn

PROFILE = "# Ko sam ja\n- Inženjer.\n## Pravila\n- Gmail: samo nacrti.\n"


def test_normalise_filters_duplicates_and_unknown_removals():
    data = {"add": [{"line": "- Inženjer.", "why": "dup"}, {"line": "Voli kratke odgovore", "why": "x"},
                    {"line": "Voli kratke odgovore"}, "Radi noću"],
            "remove": [{"line": "Gmail: samo nacrti.", "why": "changed"}, {"line": "not there"}]}
    out = prefs_learn.normalise(data, PROFILE)
    assert [a["line"] for a in out["add"]] == ["Voli kratke odgovore", "Radi noću"]
    assert [r["line"] for r in out["remove"]] == ["Gmail: samo nacrti."]
    assert "+ Voli kratke odgovore  (x)" in prefs_learn.render(out)


def test_apply_creates_section_and_removes(tmp_path):
    p = tmp_path / "profile.md"
    p.write_text(PROFILE, encoding="utf-8")
    msg = prefs_learn.apply({"add": [{"line": "Voli tabele", "why": ""}],
                             "remove": [{"line": "Gmail: samo nacrti.", "why": ""}]}, p)
    text = p.read_text(encoding="utf-8")
    assert "Gmail" not in text and text.rstrip().endswith("## Learned\n- Voli tabele")
    assert "1 added, 1 removed" in msg
    prefs_learn.apply({"add": [{"line": "Ustaje u 7", "why": ""}], "remove": []}, p)
    assert p.read_text(encoding="utf-8").count("## Learned") == 1
    assert "- Voli tabele\n- Ustaje u 7" in p.read_text(encoding="utf-8")


def test_empty_answer_is_safe():
    assert prefs_learn.normalise(None, PROFILE) == {"add": [], "remove": []}

from core import prefs_learn

PROFILE = "# Ko sam ja\n- Engineer.\n## Pravila\n- Gmail: drafts only.\n"


def test_normalise_filters_duplicates_and_unknown_removals():
    data = {"add": [{"line": "- Engineer.", "why": "dup"}, {"line": "Likes short answers", "why": "x"},
                    {"line": "Likes short answers"}, "Works at night"],
            "remove": [{"line": "Gmail: drafts only.", "why": "changed"}, {"line": "not there"}]}
    out = prefs_learn.normalise(data, PROFILE)
    assert [a["line"] for a in out["add"]] == ["Likes short answers", "Works at night"]
    assert [r["line"] for r in out["remove"]] == ["Gmail: drafts only."]
    assert "+ Likes short answers  (x)" in prefs_learn.render(out)


def test_apply_creates_section_and_removes(tmp_path):
    p = tmp_path / "profile.md"
    p.write_text(PROFILE, encoding="utf-8")
    msg = prefs_learn.apply({"add": [{"line": "Likes tables", "why": ""}],
                             "remove": [{"line": "Gmail: drafts only.", "why": ""}]}, p)
    text = p.read_text(encoding="utf-8")
    assert "Gmail" not in text and text.rstrip().endswith("## Learned\n- Likes tables")
    assert "1 added, 1 removed" in msg
    prefs_learn.apply({"add": [{"line": "Gets up at 7", "why": ""}], "remove": []}, p)
    assert p.read_text(encoding="utf-8").count("## Learned") == 1
    assert "- Likes tables\n- Gets up at 7" in p.read_text(encoding="utf-8")


def test_empty_answer_is_safe():
    assert prefs_learn.normalise(None, PROFILE) == {"add": [], "remove": []}

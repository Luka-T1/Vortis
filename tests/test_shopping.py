from core import shopping


def test_add_dedupes_across_case_and_diacritics(tmp_path):
    p = tmp_path / "s.json"
    assert shopping.add(["Mleko", "hleb"], path=p) == ["Mleko", "hleb"]
    assert shopping.add(["mleko", "Hleb", "jaja"], path=p) == ["jaja"]
    assert [i["name"] for i in shopping.items(p)] == ["Mleko", "hleb", "jaja"]


def test_remove_matches_receipt_words(tmp_path):
    p = tmp_path / "s.json"
    shopping.add(["mleko", "kafa", "jaja"], path=p)
    assert shopping.remove(["MLEKO 2.8% 1L", "kafa"], path=p) == ["mleko", "kafa"]
    left = [i["name"] for i in shopping.items(p)]
    assert "kafa" not in left and "jaja" in left


def test_split_items_handles_and():
    assert shopping.split_items("milk, bread and eggs; čaj i šećer") == ["milk", "bread", "eggs", "čaj", "šećer"]


def test_spend_and_brief(tmp_path):
    p = tmp_path / "s.json"
    assert shopping.brief_line(p) == "" and shopping.spoken_list(p) == "The shopping list is empty."
    shopping.record_spend(1200, "RSD", "Maxi", p)
    shopping.record_spend(300.5, "RSD", "Idea", p)
    assert shopping.month_spend(path=p) == {"RSD": 1500.5}
    shopping.add(["sir"], "200 g", p)
    assert shopping.spoken_list(p) == "1 item(s) on the list: 200 g sir."


def test_parse_due():
    assert shopping.parse_due("2026-12-05").day == 5
    assert shopping.parse_due(None) is None and shopping.parse_due("soon") is None

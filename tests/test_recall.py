from core import recall


def test_search_finds_words_across_diacritics(tmp_path):
    db = tmp_path / "r.db"
    recall.add("user", "Preporučio mi je knjigu Thinking Fast and Slow", db)
    recall.add("assistant", "Zapamtio sam, gospodine.", db)
    recall.add("user", "Kakvo je vreme sutra", db)
    rows = recall.search("preporucio knjigu", path=db)
    assert len(rows) == 1 and "Thinking" in rows[0]["text"]


def test_prefix_and_days_limit(tmp_path):
    db = tmp_path / "r.db"
    recall.add("user", "poslovni plan za diplomski", db)
    assert recall.search("posl", path=db)
    assert recall.search("plan", days=1, path=db)
    assert recall.search("nepostojeca", path=db) == []


def test_empty_and_blank_inputs(tmp_path):
    db = tmp_path / "r.db"
    recall.add("user", "   ", db)
    assert recall.search("", path=db) == []
    assert recall.recent(1, path=db) == []
    assert recall.format_rows([]) == "Nothing found."


def test_match_expression_ignores_operators():
    assert recall.match_expression('ab "cd" OR ef*') == '"ab"* OR "cd"* OR "OR"* OR "ef"*'

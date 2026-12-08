from core import recall


def test_search_finds_words_across_diacritics(tmp_path):
    db = tmp_path / "r.db"
    recall.add("user", "He recommended the book Thinking Fast and Slow at the café", db)
    recall.add("assistant", "I will remember that, sir.", db)
    recall.add("user", "What is the weather tomorrow", db)
    rows = recall.search("recommended cafe", path=db)
    assert len(rows) == 1 and "Thinking" in rows[0]["text"]


def test_prefix_and_days_limit(tmp_path):
    db = tmp_path / "r.db"
    recall.add("user", "business plan for the thesis", db)
    assert recall.search("busin", path=db)
    assert recall.search("plan", days=1, path=db)
    assert recall.search("nonexistent", path=db) == []


def test_empty_and_blank_inputs(tmp_path):
    db = tmp_path / "r.db"
    recall.add("user", "   ", db)
    assert recall.search("", path=db) == []
    assert recall.recent(1, path=db) == []
    assert recall.format_rows([]) == "Nothing found."


def test_match_expression_ignores_operators():
    assert recall.match_expression('ab "cd" OR ef*') == '"ab"* OR "cd"* OR "OR"* OR "ef"*'

from memory import memory_manager as mm


def test_sessions_are_kept_and_told_once(tmp_path, monkeypatch):
    monkeypatch.setattr(mm, "MEMORY_PATH", tmp_path / "long_term.json")
    for i in range(5):
        mm.save_session_summary(f"talked about plan {i}", "Serbian")
    last = mm.pop_last_session()
    assert last["summary"] == "talked about plan 4"
    assert mm.pop_last_session() is None
    memory = mm.load_memory()
    assert len(memory["sessions"]) == 5
    block = mm.format_memory_for_prompt(memory)
    assert "talked about plan 4" in block and "talked about plan 2" in block
    assert "talked about plan 1" not in block

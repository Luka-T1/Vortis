from plugins import morning_brief


def test_split_keeps_spoken_part_and_detail():
    spoken, detail = morning_brief.split("Good morning.\n---\n# Details")
    assert spoken == "Good morning."
    assert detail == "# Details"


def test_read_instruction_asks_for_the_whole_text():
    text = morning_brief.read_instruction("English", "Good morning.")
    assert "all the way to the end" in text and text.endswith("Good morning.")


def test_brief_is_read_once_a_day(tmp_path, monkeypatch):
    monkeypatch.setattr(morning_brief, "BRIEFS", tmp_path)
    morning_brief.today_path().write_text("Good morning.", encoding="utf-8")
    assert not morning_brief.was_read()
    morning_brief.mark_read()
    assert morning_brief.was_read()
    assert morning_brief.today_path().parent == tmp_path

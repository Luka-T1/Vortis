from plugins import morning_brief


def test_split_keeps_spoken_part_and_detail():
    spoken, detail = morning_brief.split("Good morning.\n---\n# Details")
    assert spoken == "Good morning."
    assert detail == "# Details"


def test_the_brief_is_shown_whole_and_not_read():
    assert morning_brief.on_screen("Good morning.\n---\n# Details") == "Good morning.\n\n# Details"
    assert morning_brief.on_screen("Only one part.") == "Only one part."
    text = morning_brief.shown_instruction("Serbian")
    assert "Serbian" in text and "Do not read it" in text


def test_brief_is_read_once_a_day(tmp_path, monkeypatch):
    monkeypatch.setattr(morning_brief, "BRIEFS", tmp_path)
    morning_brief.today_path().write_text("Good morning.", encoding="utf-8")
    assert not morning_brief.was_read()
    morning_brief.mark_read()
    assert morning_brief.was_read()
    assert morning_brief.today_path().parent == tmp_path

import pytest

from core import digest, llm_cli


def test_vtt_drops_timing_tags_and_repeats():
    vtt = ("WEBVTT\nKind: captions\nLanguage: en\n\n00:00:01.000 --> 00:00:02.000\n"
           "<c>Downforce</c> grows with speed\n\n00:00:02.000 --> 00:00:03.000\n"
           "Downforce grows with speed\n\n00:00:03.000 --> 00:00:04.000\nsquared &amp; more\n")
    assert digest.vtt_to_text(vtt) == "Downforce grows with speed squared & more"


def test_html_to_text_strips_scripts():
    page = "<html><script>x=1</script><h1>Title</h1><p>One</p><p>Two &amp; three</p></html>"
    text = digest.html_to_text(page)
    assert "x=1" not in text and "Title" in text and "Two & three" in text


def test_find_url():
    assert digest.find_url("see https://youtu.be/abc). now") == "https://youtu.be/abc"
    assert digest.find_url("no link") == ""
    assert digest.YOUTUBE.search("https://www.youtube.com/watch?v=x")


def test_validate_keeps_only_sound_questions():
    data = digest.validate({
        "spoken": "s", "summary": "m",
        "quiz": [{"q": "ok", "options": ["a", "b", "c", "d"], "answer": 2, "why": "w"},
                 {"q": "bad index", "options": ["a", "b"], "answer": 5},
                 {"q": "", "options": ["a", "b"], "answer": 0}],
        "cards": [{"front": "f", "back": "b"}, {"front": "", "back": "x"}, "junk"],
    })
    assert [q["q"] for q in data["quiz"]] == ["ok"]
    assert data["cards"] == [{"front": "f", "back": "b"}]
    assert "C) c" in digest.quiz_markdown(data["quiz"])


def test_extract_json_variants():
    assert llm_cli.extract_json('Sure:\n```json\n{"a": 1}\n```') == {"a": 1}
    assert llm_cli.extract_json('text [1, 2] tail') == [1, 2]
    with pytest.raises(ValueError):
        llm_cli.extract_json("nothing")

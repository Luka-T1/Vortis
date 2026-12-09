import threading
import time

import pytest

from core import read_aloud


def test_markdown_becomes_speakable_paragraphs():
    md = ("# Title\n\nFirst line with a [link](http://x.y) and **bold**.\nSame paragraph.\n\n"
          "| a | b |\n|---|---|\n\n- item one\n- item two\n\n```\ncode\n```\n")
    pars = read_aloud.paragraphs(md)
    assert pars[0] == "Title"
    assert pars[1] == "First line with a link and bold . Same paragraph."
    assert "item one item two" in pars


def test_chunks_respect_sentences_and_limits():
    text = " ".join(f"Sentence number {i} is here." for i in range(60))
    parts = read_aloud.chunks(text, 120)
    assert all(len(p) <= 120 for p in parts) and " ".join(parts) == text
    assert all(len(p) <= 50 for p in read_aloud.chunks("x" * 130, 50))


def test_text_of_docx_and_html(tmp_path):
    from docx import Document

    d = Document()
    d.add_paragraph("Hello from Word.")
    d.save(tmp_path / "a.docx")
    assert "Hello from Word." in read_aloud.text_of(tmp_path / "a.docx")
    (tmp_path / "b.html").write_text("<p>One</p><script>bad()</script><p>Two &amp; three</p>")
    t = read_aloud.text_of(tmp_path / "b.html")
    assert "One" in t and "Two & three" in t and "bad" not in t
    with pytest.raises(FileNotFoundError):
        read_aloud.text_of(tmp_path / "missing.pdf")


class Speaker:
    rate = 24000

    def __init__(self, fail_on=""):
        self.said = []
        self.fail_on = fail_on

    def synth(self, text):
        if self.fail_on and self.fail_on in text:
            raise RuntimeError("quota")
        self.said.append(text)
        return b"\x00\x00" * 10


def _reader(text, speaker, played, **kw):
    def play(pcm, rate, stop):
        played.append(pcm)
        time.sleep(0.02)
    return read_aloud.Reader("Doc", text, speaker, play=play, **kw)


def test_reads_everything_in_order_and_reports_end():
    sp, played, ends, guard = Speaker(), [], [], []
    r = _reader("One.\n\nTwo.\n\nThree.", sp, played, on_end=ends.append, guard=guard.append)
    r.start()
    r.thread.join(5)
    assert sp.said == ["One.", "Two.", "Three."] and len(played) == 3
    assert ends == ["finished"] and guard[0] is True and guard[-1] is False


def test_stop_pause_and_jump():
    sp, played, ends = Speaker(), [], []
    text = "\n\n".join(f"Paragraph {i}." for i in range(40))
    r = _reader(text, sp, played, on_end=ends.append)
    r.pause()
    r.start()
    time.sleep(0.2)
    assert played == []
    r.goto(30)
    r.resume()
    time.sleep(0.15)
    assert r.index >= 30
    r.stop()
    r.thread.join(5)
    assert ends == ["stopped"] and len(played) < 12


def test_synth_error_stops_with_reason():
    ends = []
    r = _reader("Fine.\n\nBroken here.\n\nNever.", Speaker("Broken"), [], on_end=ends.append)
    r.start()
    r.thread.join(5)
    assert ends and ends[0].startswith("error") and "quota" in ends[0]


def test_render_highlights_current():
    r = read_aloud.Reader("Doc", "A.\n\nB.\n\nC.", Speaker())
    r.index = 1
    html = r.render()
    assert "paragraph 2 of 3" in html and html.count("<p") == 3


def test_empty_document_is_refused():
    with pytest.raises(ValueError):
        read_aloud.Reader("Doc", "   \n\n ---", Speaker())

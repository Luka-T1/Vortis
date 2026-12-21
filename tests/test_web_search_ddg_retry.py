import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from actions import web_search


def _fake(answers):
    class D:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def text(self, query, max_results=6):
            got = answers.pop(0)
            if isinstance(got, Exception):
                raise got
            return got
    return D


def test_an_empty_ddg_answer_is_tried_once_more(monkeypatch):
    answers = [RuntimeError("No results found."), [{"title": "T", "body": "B", "href": "u"}]]
    monkeypatch.setattr(web_search, "_get_ddgs", lambda: _fake(answers))
    got = web_search._ddg_search("q", pause=0)
    assert got == [{"title": "T", "snippet": "B", "url": "u"}] and answers == []


def test_ddg_gives_up_after_two_tries(monkeypatch):
    answers = [RuntimeError("x"), [], ["never"]]
    monkeypatch.setattr(web_search, "_get_ddgs", lambda: _fake(answers))
    assert web_search._ddg_search("q", pause=0) == [] and answers == [["never"]]

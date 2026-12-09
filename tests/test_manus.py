import threading

import pytest

from core import manus


class Resp:
    def __init__(self, data, status=200):
        self.data, self.status_code = data, status

    def json(self):
        return self.data


class FakeHttp:
    def __init__(self, pages):
        self.pages = list(pages)
        self.posts = []
        self.gets = []

    def post(self, url, headers=None, json=None):
        self.posts.append((url.rsplit("/", 1)[-1], json, headers))
        if url.endswith("task.create"):
            return Resp({"ok": True, "task_id": "t1", "task_url": "https://manus.im/app/t1"})
        return Resp({"ok": True})

    def get(self, url, headers=None, params=None):
        self.gets.append(params)
        return Resp(self.pages.pop(0) if self.pages else {"messages": []})


def status(s, mid, **detail):
    return {"id": mid, "type": "status_update", "status_update": {"agent_status": s, "status_detail": detail}}


def said(text, mid):
    return {"id": mid, "type": "assistant_message", "assistant_message": {"content": text}}


def test_runs_a_task_to_the_end():
    http = FakeHttp([{"messages": [status("running", "1"), said("working", "2")], "has_more": True,
                      "next_cursor": "c"},
                     {"messages": [said("report", "3")]},
                     {"messages": [status("stopped", "4")]}])
    events = []
    out = manus.Manus(key="k", base="https://x/v2", poll=0, http=http, sleep=lambda s: None).run(
        "research", on_event=lambda k, t: events.append(k))
    assert out == {"text": "report", "url": "https://manus.im/app/t1", "task_id": "t1"}
    assert http.posts[0][0] == "task.create" and http.posts[0][2]["x-manus-api-key"] == "k"
    assert http.posts[0][1]["interactive_mode"] is False
    assert http.gets[1]["cursor"] == "c" and http.gets[2]["start_event_id"] == "3"
    assert events[0] == "started"


def test_answers_one_question_then_gives_up():
    http = FakeHttp([{"messages": [status("waiting", "1", waiting_for_event_type="AskUser",
                                          waiting_description="which city?")]},
                     {"messages": [status("waiting", "2", waiting_for_event_type="AskUser",
                                          waiting_description="which city?")]}])
    with pytest.raises(manus.ManusError, match="which city"):
        manus.Manus(key="k", base="https://x", http=http, sleep=lambda s: None).run("job")
    assert [p[0] for p in http.posts] == ["task.create", "task.sendMessage"]


def test_errors_and_missing_key(monkeypatch):
    monkeypatch.setattr(manus, "config", lambda: {"base_url": "https://x", "api_key": "", "profile": "standard"})
    with pytest.raises(manus.ManusError, match="MANUS_API_KEY"):
        manus.Manus(http=FakeHttp([])).run("job")
    http = FakeHttp([{"messages": [{"id": "1", "type": "error_message", "error_message": {"content": "boom"}}]}])
    with pytest.raises(manus.ManusError, match="boom"):
        manus.Manus(key="k", base="https://x", http=http, sleep=lambda s: None).run("job")


def test_cancel_stops_the_remote_task():
    stop = threading.Event()
    stop.set()
    http = FakeHttp([])
    with pytest.raises(manus.ManusError, match="cancelled"):
        manus.Manus(key="k", base="https://x", http=http, sleep=lambda s: None).run("job", cancel=stop)
    assert http.posts[-1][0] == "task.stop"

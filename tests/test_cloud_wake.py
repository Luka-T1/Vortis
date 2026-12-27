import json

import httpx
import pytest

from core import cloud_wake, duet_bridge
from plugins import delegate_to_duet

TOKEN = "sk-ant-oat01-tajna"


@pytest.fixture
def wake(tmp_path, monkeypatch):
    calls = []
    state = {"reply": 200}
    monkeypatch.setattr(cloud_wake, "STATE", tmp_path / "wake.json")
    monkeypatch.setattr(cloud_wake, "settings", lambda: ("trig_1", TOKEN))

    def post(url, **kw):
        calls.append((url, kw))
        if isinstance(state["reply"], Exception):
            raise state["reply"]
        return httpx.Response(state["reply"], json={})

    monkeypatch.setattr(httpx, "post", post)
    return calls, state


def test_fire_sends_the_request_once(wake):
    calls, _ = wake
    assert cloud_wake.fire("id1", "Naslov", "Tekst")[0]
    url, kw = calls[0]
    assert url.endswith("/routines/trig_1/fire") and kw["headers"]["Authorization"] == f"Bearer {TOKEN}"
    assert "id: id1" in kw["json"]["text"] and "Tekst" in kw["json"]["text"]


@pytest.mark.parametrize("reply", [401, 429, 500, httpx.ReadTimeout("x"), httpx.ConnectError(TOKEN)])
def test_a_failure_is_told_and_never_retried(wake, reply):
    calls, state = wake
    state["reply"] = reply
    started, note = cloud_wake.fire("id1", "a", "b")
    assert not started and len(calls) == 1 and TOKEN not in note


def test_daily_limit(wake):
    calls, _ = wake
    results = [cloud_wake.fire("id", "a", "b")[0] for _ in range(cloud_wake.MAX_PER_DAY + 1)]
    assert results[-1] is False and len(calls) == cloud_wake.MAX_PER_DAY


def test_save_takes_the_address_and_checks_the_token(monkeypatch):
    from memory import config_manager

    saved = {}
    monkeypatch.setattr(config_manager, "save_plugin_config", lambda name, values: saved.update({name: values}))
    cloud_wake.save("https://api.anthropic.com/v1/claude_code/routines/trig_9a/fire", TOKEN)
    assert saved == {"duet_wake": {"routine_id": "trig_9a", "fire_token": TOKEN}}
    for routine, token in (("nema", TOKEN), ("trig_1", "sk-ant-api03-x")):
        with pytest.raises(ValueError):
            cloud_wake.save(routine, token)


def test_the_token_is_stored_as_a_secret():
    from core import secretstore

    assert secretstore.is_secret_name("fire_token")


class Player:
    def __init__(self):
        self.said, self.logs = [], []
        self.request_say, self.write_log = self.said.append, self.logs.append


def test_delegate_without_setup_waits_for_the_usual_time(monkeypatch):
    monkeypatch.setattr(duet_bridge, "send_to_duet", lambda *a, **k: "id1")
    monkeypatch.setattr(cloud_wake, "configured", lambda: False)
    monkeypatch.setattr(cloud_wake, "fire", lambda *a: pytest.fail("fired"))
    assert "7:00 or 21:00" in delegate_to_duet.run({"title": "a", "body": "b"})


def test_wake_speeds_up_the_inbox_and_says_when_it_failed(monkeypatch):
    monkeypatch.setattr(duet_bridge, "_fast_until", 0.0)
    player = Player()
    monkeypatch.setattr(cloud_wake, "fire", lambda *a: (True, "ok"))
    delegate_to_duet._wake("id1", "a", "b", "normal", player)
    assert duet_bridge._fast_until > 0 and not player.said
    monkeypatch.setattr(cloud_wake, "fire", lambda *a: (False, "Duet nije probuđen."))
    delegate_to_duet._wake("id1", "a", "b", "normal", player)
    assert "7:00" in player.said[0]


def test_poller_stops_at_once():
    poller = duet_bridge.Poller(interval=60)
    poller.start()
    poller.stop()
    poller.thread.join(5)
    assert not poller.thread.is_alive()

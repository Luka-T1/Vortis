import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from dashboard import server


def test_qr_login_is_throttled_like_the_pin_login():
    dash = server.DashboardServer()
    client = TestClient(dash.app)
    for _ in range(server._LOGIN_MAX_TRIES):
        assert "Link Expired" in client.get("/auto-login", params={"key": "WRONGKEY"}).text
    key = dash.new_key()
    assert "Link Expired" in client.get("/auto-login", params={"key": key}).text
    assert key in dash._pending_keys


def test_qr_login_accepts_a_fresh_key():
    dash = server.DashboardServer()
    client = TestClient(dash.app)
    key = dash.new_key()
    page = client.get("/auto-login", params={"key": key}).text
    assert "jarvis_token" in page and key not in dash._pending_keys


def signed_in(dash, *tokens):
    for tok in tokens:
        dash._tokens[tok] = time.time()


def closed(ws):
    with pytest.raises(WebSocketDisconnect) as e:
        ws.receive_json()
    return e.value.code == 4001


def stays_empty(queue):
    end = time.monotonic() + 0.5
    while queue.empty() and time.monotonic() < end:
        time.sleep(0.01)
    return queue.empty()


def test_revoke_closes_open_sockets_and_cancels_keys():
    dash = server.DashboardServer()
    signed_in(dash, "mine", "other")
    with TestClient(dash.app) as client:
        key = dash.new_key()
        with client.websocket_connect("/ws?token=mine") as mine, client.websocket_connect("/ws?token=other") as other:
            reply = client.post("/api/revoke-devices", headers={"Authorization": "Bearer mine"})
            assert reply.json()["sessions_ended"] == 1
            client.portal.call(dash.broadcast, {"type": "sys", "text": "still here"})
            assert closed(other)
            assert mine.receive_json()["text"] == "still here"
            mine.send_json({"type": "command", "text": "hello"})
            assert not stays_empty(dash._command_queue)
        assert key not in dash._pending_keys


@pytest.mark.parametrize("path", ["/ws", "/ws/phone-audio"])
def test_socket_is_refused_once_its_token_has_ended(path):
    dash = server.DashboardServer()
    signed_in(dash, "tok")
    with TestClient(dash.app) as client:
        with client.websocket_connect(f"{path}?token=tok") as ws:
            dash._tokens["tok"] -= server._TOKEN_TTL_SECONDS + 1
            if path == "/ws":
                ws.send_json({"type": "command", "text": "hello"})
                assert stays_empty(dash._command_queue)
            else:
                ws.send_bytes(b"00")
                assert stays_empty(dash._phone_audio_queue)
            assert closed(ws)


def test_broadcast_skips_an_expired_socket():
    dash = server.DashboardServer()
    signed_in(dash, "tok")
    with TestClient(dash.app) as client:
        with client.websocket_connect("/ws?token=tok") as ws:
            dash._tokens["tok"] -= server._TOKEN_TTL_SECONDS + 1
            client.portal.call(dash.broadcast, {"type": "sys", "text": "private"})
            with pytest.raises(WebSocketDisconnect):
                ws.receive_json()

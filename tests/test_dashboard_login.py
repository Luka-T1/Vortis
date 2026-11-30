import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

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

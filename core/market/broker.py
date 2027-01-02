from __future__ import annotations

from pathlib import Path

import requests

from core.market.kit import HOME, MarketError

PAPER_URL = "https://paper-api.alpaca.markets"
KEYS = HOME / "trader.env"
TIMEOUT = 15
NUMERIC = ("qty", "notional", "limit_price", "stop_price", "trail_price", "trail_percent")
PLAIN = ("symbol", "side", "type", "time_in_force", "extended_hours", "client_order_id", "order_class")


def keys(path: Path = KEYS) -> tuple[str, str]:
    found = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            k, sep, v = line.partition("=")
            if sep:
                found[k.strip().upper()] = v.strip().strip('"').strip("'")
    key = found.get("APCA_API_KEY_ID", "")
    secret = found.get("APCA_API_SECRET_KEY", "")
    if not key or not secret:
        raise MarketError(f"Alpaca paper keys are missing: put APCA_API_KEY_ID and APCA_API_SECRET_KEY in {path}")
    return key, secret


def to_rest(tool_input: dict) -> dict:
    body = {k: tool_input[k] for k in PLAIN if tool_input.get(k) is not None}
    for k in NUMERIC:
        if tool_input.get(k) is not None:
            body[k] = str(tool_input[k])
    tp = tool_input.get("take_profit_limit_price")
    sl = tool_input.get("stop_loss_stop_price")
    sll = tool_input.get("stop_loss_limit_price")
    if tp is not None:
        body["take_profit"] = {"limit_price": str(tp)}
    if sl is not None:
        body["stop_loss"] = {"stop_price": str(sl)}
        if sll is not None:
            body["stop_loss"]["limit_price"] = str(sll)
    if (tp is not None or sl is not None) and "order_class" not in body:
        body["order_class"] = "bracket" if tp is not None and sl is not None else "oto"
    if not body.get("symbol") or not body.get("side"):
        raise MarketError("the order has no symbol or side")
    return body


class Paper:
    def __init__(self, session=None, path: Path = KEYS):
        key, secret = keys(path)
        self.http = session or requests.Session()
        self.headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}

    def _call(self, method: str, path: str, **kw):
        try:
            r = self.http.request(method, PAPER_URL + path, headers=self.headers, timeout=TIMEOUT, **kw)
        except requests.RequestException as e:
            raise MarketError(f"Alpaca did not answer: {e}") from e
        if r.status_code >= 400:
            try:
                msg = r.json().get("message") or r.text
            except ValueError:
                msg = r.text
            raise MarketError(f"Alpaca refused ({r.status_code}): {str(msg)[:300]}")
        return r.json() if r.content else {}

    def account(self) -> dict:
        return self._call("GET", "/v2/account")

    def positions(self) -> list:
        return self._call("GET", "/v2/positions")

    def open_orders(self) -> list:
        return self._call("GET", "/v2/orders", params={"status": "open", "limit": 500})

    def clock(self) -> dict:
        return self._call("GET", "/v2/clock")

    def submit(self, tool_input: dict) -> dict:
        return self._call("POST", "/v2/orders", json=to_rest(tool_input))

    def cancel_all(self) -> list:
        return self._call("DELETE", "/v2/orders") or []

    def cancel_entries(self) -> list:
        entries = [o for o in self.open_orders() if o.get("side") == "buy"]
        for o in entries:
            self._call("DELETE", f"/v2/orders/{o['id']}")
        return entries

    def close_all(self) -> list:
        return self._call("DELETE", "/v2/positions", params={"cancel_orders": "true"}) or []

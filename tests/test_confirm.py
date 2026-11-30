from core import confirm


def test_a_second_confirmation_does_not_replace_the_first(monkeypatch):
    shown = []
    monkeypatch.setattr(confirm, "_pending", None)
    confirm.bind(lambda t, d: shown.append(t), lambda: None)
    try:
        ran = []
        assert confirm.request("market-order", "PAPER ORDER", "", lambda: ran.append("order") or "ok") \
            .startswith("[CONFIRMATION_PENDING]")
        refused = confirm.request("claude-tokens", "CLAUDE", "", lambda: ran.append("claude") or "ok")
        assert "already on screen" in refused and confirm.pending_key() == "market-order"
        assert confirm.request("market-order", "PAPER ORDER 2", "", lambda: "ok").startswith("[CONFIRMATION_PENDING]")
        assert shown == ["PAPER ORDER", "PAPER ORDER 2"]
        confirm.resolve(False)
        assert confirm.pending_key() == ""
        assert confirm.request("claude-tokens", "CLAUDE", "", lambda: "ok").startswith("[CONFIRMATION_PENDING]")
        confirm.resolve(False)
    finally:
        confirm.bind(None, None)

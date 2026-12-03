from core import verify


def test_parse_reads_the_verdict():
    assert verify._parse('{"visible": true, "problem": ""}') == (True, "")
    assert verify._parse('x {"visible": false, "problem": "behind Edge"} y') == (False, "behind Edge")
    assert verify._parse("no json") == (None, "")


def test_local_model_is_asked_first_and_cloud_only_when_it_cannot_answer(monkeypatch):
    calls = []
    monkeypatch.setattr(verify, "_screenshot", lambda: b"jpg")
    monkeypatch.setattr(verify, "_local", lambda *a: calls.append("local") or "garbage")
    monkeypatch.setattr(verify, "_cloud", lambda *a: calls.append("cloud") or '{"visible": false, "problem": "hidden"}')
    assert verify.visible("a chart") == (False, "hidden")
    assert calls == ["local", "cloud"]
    calls.clear()
    monkeypatch.setattr(verify, "_local", lambda *a: calls.append("local") or '{"visible": true}')
    assert verify.visible("a chart") == (True, "")
    assert calls == ["local"]

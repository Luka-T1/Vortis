from core import router


def test_schema_becomes_gemini_style():
    tools = [{"name": "run", "description": "d", "input_schema": {
        "type": "object", "additionalProperties": False,
        "properties": {"cmd": {"type": "string", "default": "x"}, "n": {"type": ["integer", "null"]}},
        "required": ["cmd"]}},
        {"name": "ping", "description": "p", "input_schema": {"type": "object", "properties": {}}}]
    out = router.declarations(tools)
    assert out[0]["parameters"]["type"] == "OBJECT"
    assert out[0]["parameters"]["properties"]["cmd"] == {"type": "STRING"}
    assert out[0]["parameters"]["properties"]["n"]["type"] == "INTEGER"
    assert "additionalProperties" not in out[0]["parameters"]
    assert "parameters" not in out[1]


def test_messages_become_turns():
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "q"},
        {"role": "assistant", "content": "", "tool_calls": [
            {"function": {"name": "a", "arguments": "{\"x\": 1}"}},
            {"function": {"name": "b", "arguments": "{}"}}]},
        {"role": "tool", "name": "a", "content": "ra"},
        {"role": "tool", "name": "b", "content": "rb"},
    ]
    system, turns = router.turns_from(msgs)
    assert system == "sys"
    assert [t["role"] for t in turns] == ["user", "model", "tool"]
    assert turns[1]["calls"][0]["args"] == {"x": 1}
    ids = [c["id"] for c in turns[1]["calls"]]
    assert [r["id"] for r in turns[2]["results"]] == ids


def test_complexity():
    assert router.is_complex("anything", deep=True)
    assert not router.is_complex("find the morning brief file")
    assert router.is_complex("analyse and optimise the design and compare the options")


def test_calculate():
    assert router.calculate({"expression": "2^10 + sqrt(16)"}) == "1028.0"
    assert router.calculate({"expression": "__import__('os')"}).startswith("error")


def test_router_prefers_cheap_and_keeps_claude_for_hard_work(monkeypatch):
    from core import models

    calls = []

    class Fake:
        label = ""

        def complete(self, *a, **k):
            calls.append(("claude", k.get("model")))
            return "from claude", []

    answers = {"gemini": "from gemini"}

    def ask(self, rung, system, turns, decls, level, cfg, timeout, temperature, claude):
        if rung == "claude":
            text, _ = claude()
            return {"text": text, "calls": []}
        if rung not in answers:
            raise RuntimeError("down")
        return {"text": answers[rung], "calls": []}

    monkeypatch.setattr(models, "settings", lambda: {**models.DEFAULTS, "order": ["gemini"]})
    monkeypatch.setattr(models, "configured", lambda r, cfg=None, probe=True: True)
    monkeypatch.setattr(models.Cascade, "_ask", ask)
    models.reset_cooling()

    r = router.Router("t", claude=lambda: Fake(), log=lambda *_: None)
    assert r.complete([{"role": "user", "content": "q"}])[0] == "from gemini"
    assert r.complete([{"role": "user", "content": "q"}], model="opus")[0] == "from claude"

    answers.clear()
    try:
        r.complete([{"role": "user", "content": "q"}])
        raise AssertionError("a light task must not reach Claude")
    except models.NoModel:
        pass
    hard = "analyse and optimise the design, then compare the options"
    assert r.complete([{"role": "user", "content": hard}])[0] == "from claude"
    assert calls == [("claude", "opus"), ("claude", None)]

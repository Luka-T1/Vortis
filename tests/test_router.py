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


def test_router_prefers_cheap_and_falls_back():
    calls = []

    class Fake:
        label = ""

        def complete(self, *a, **k):
            calls.append(("claude", k.get("model")))
            return "from claude", []

    r = router.Router("t", claude=lambda: Fake(), log=lambda *_: None)
    r.cheap = lambda m, t=None: ("from gemini", [])
    assert r.complete([{"role": "user", "content": "q"}])[0] == "from gemini"
    assert r.complete([{"role": "user", "content": "q"}], model="opus")[0] == "from claude"

    def boom(m, t=None):
        raise RuntimeError("down")

    r.cheap = boom
    assert r.complete([{"role": "user", "content": "q"}])[0] == "from claude"
    assert calls == [("claude", "opus"), ("claude", None)]

import json

import pytest

from core import models
from providers.base import FunctionCall


@pytest.fixture
def cascade(monkeypatch):
    state = {"cfg": {**models.DEFAULTS}, "up": {"gemini", "deepseek", "ollama"}, "seen": []}
    monkeypatch.setattr(models, "settings", lambda: state["cfg"])
    monkeypatch.setattr(models, "configured", lambda r, cfg=None, probe=True: r == "claude" or r in state["up"])
    models.reset_cooling()
    yield state
    models.reset_cooling()


def fake_ask(replies, seen):
    def ask(self, rung, system, turns, decls, level, cfg, timeout, temperature, claude):
        seen.append(rung)
        out = replies.get(rung)
        if isinstance(out, Exception):
            raise out
        if out is None:
            raise RuntimeError("not reachable")
        return out
    return ask


def test_ladder_keeps_claude_for_hard_tasks(cascade):
    assert models.ladder(models.EASY) == ["gemini", "deepseek", "ollama"]
    assert models.ladder(models.NORMAL) == ["gemini", "deepseek", "ollama"]
    assert models.ladder(models.HARD)[-1] == "claude"
    cascade["cfg"] = {**models.DEFAULTS, "claude": "never"}
    assert "claude" not in models.ladder(models.HARD)
    cascade["cfg"] = {**models.DEFAULTS, "claude": "always", "order": ["ollama", "gemini"]}
    assert models.ladder(models.EASY) == ["ollama", "gemini", "claude"]


def test_ladder_skips_what_is_not_set_up(cascade):
    cascade["up"] = {"gemini"}
    assert models.ladder(models.NORMAL) == ["gemini"]


def test_falls_through_and_rests_a_failing_rung(cascade, monkeypatch):
    seen = []
    replies = {"gemini": RuntimeError("503 overloaded"), "deepseek": RuntimeError("429 rate limit"),
               "ollama": {"text": "local answer", "calls": []}}
    monkeypatch.setattr(models.Cascade, "_ask", fake_ask(replies, seen))
    c = models.Cascade(log=lambda *_: None)
    assert c.turn("", [{"role": "user", "text": "hi"}], level=models.EASY)["rung"] == "ollama"
    assert seen == ["gemini", "deepseek", "ollama"]
    assert models.cooling("deepseek")
    assert not models.cooling("gemini")
    seen.clear()
    c.turn("", [{"role": "user", "text": "hi"}], level=models.EASY)
    assert seen == ["gemini", "ollama"]


def test_bad_answers_escalate_without_resting(cascade, monkeypatch):
    seen = []
    replies = {"gemini": {"text": "", "calls": []},
               "deepseek": {"text": "", "calls": [{"id": "1", "name": "rm_rf", "args": {}, "sig": ""}]},
               "ollama": {"text": "", "calls": [{"id": "2", "name": "open_app", "args": {"name": "x"}, "sig": ""}]}}
    monkeypatch.setattr(models.Cascade, "_ask", fake_ask(replies, seen))
    c = models.Cascade(log=lambda *_: None)
    reply = c.turn("", [{"role": "user", "text": "open x"}], [{"name": "open_app"}], level=models.EASY)
    assert reply["rung"] == "ollama"
    assert reply["calls"][0]["name"] == "open_app"
    assert not models.cooling("gemini") and not models.cooling("deepseek")


def test_nothing_answers_raises(cascade, monkeypatch):
    monkeypatch.setattr(models.Cascade, "_ask", fake_ask({}, []))
    with pytest.raises(models.NoModel):
        models.Cascade(log=lambda *_: None).turn("", [{"role": "user", "text": "x"}])


def test_cheap_only_never_reaches_claude(cascade, monkeypatch):
    seen = []
    monkeypatch.setattr(models.Cascade, "_ask", fake_ask({}, seen))
    with pytest.raises(models.NoModel):
        models.Cascade(log=lambda *_: None).turn("", [], level=models.HARD, cheap_only=True)
    assert "claude" not in seen


def test_compat_rungs_get_openai_messages(cascade, monkeypatch):
    sent = {}

    class Fake:
        def complete(self, messages, tools=None, timeout=None, temperature=None):
            sent.update(messages=messages, tools=tools, timeout=timeout)
            return "<think>hmm</think>Done.", [FunctionCall(id="", name="calc", args={"e": "1+1"})]

    cascade["up"] = {"deepseek"}
    cascade["cfg"] = {**models.DEFAULTS, "deepseek": {**models.DEFAULTS["deepseek"], "api_key": "k"}}
    monkeypatch.setattr(models, "_compat", lambda conf: sent.setdefault("conf", conf) and Fake())
    msgs = [{"role": "system", "content": "be exact"}, {"role": "user", "content": "q"},
            {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "calc", "arguments": "{}"}}]},
            {"role": "tool", "name": "calc", "content": "2"}]
    tools = [{"type": "function", "function": {"name": "calc", "description": "d",
                                               "parameters": {"type": "object", "properties": {"e": {"type": "string"}}}}}]
    text, calls = models.Cascade(log=lambda *_: None).complete(msgs, tools, level=models.NORMAL)
    assert text == "Done."
    assert calls[0].name == "calc" and calls[0].id
    roles = [m["role"] for m in sent["messages"]]
    assert roles == ["system", "user", "assistant", "tool"]
    assert sent["messages"][2]["tool_calls"][0]["id"] == sent["messages"][3]["tool_call_id"]
    assert sent["tools"][0]["function"]["parameters"]["properties"]["e"]["type"] == "string"
    assert sent["conf"]["model"] == "deepseek-flash"


def test_hard_work_uses_the_strong_deepseek_model():
    cfg = {**models.DEFAULTS}
    assert models.model_of("deepseek", models.HARD, cfg) == "deepseek-v4-pro"
    assert models.model_of("deepseek", models.EASY, cfg) == "deepseek-flash"


def test_grade():
    assert models.grade("what time is it") == models.EASY
    assert models.grade("what time is it", tools=True) == models.NORMAL
    assert models.grade("analyse and optimise the design and compare the options") == models.HARD
    assert models.grade("x", deep=True) == models.HARD


def test_secret_reads_the_key_file(tmp_path, monkeypatch):
    f = tmp_path / "cloud-keys.env"
    f.write_text('ELEVENLABS_API_KEY=a\nDEEPSEEK_API_KEY="sk-123"\n', encoding="utf-8")
    monkeypatch.setattr(models, "KEYS_FILE", f)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    assert models.secret("DEEPSEEK_API_KEY") == "sk-123"
    monkeypatch.setenv("DEEPSEEK_API_KEY", "env")
    assert models.secret("DEEPSEEK_API_KEY") == "env"
    assert models.secret("MANUS_API_KEY") == ""


def test_ollama_config_follows_the_local_model_setting(monkeypatch):
    from core import llm_client

    monkeypatch.setattr(llm_client, "get_llm_settings", lambda: ("http://localhost:11434", "qwen3:8b"))
    oc = models.ollama_config({**models.DEFAULTS})
    assert oc["base_url"] == "http://127.0.0.1:11434/v1"
    assert oc["model"] == "qwen3:8b"
    oc = models.ollama_config({**models.DEFAULTS, "ollama": {"base_url": "http://box:1/v1", "model": "m"}})
    assert oc == {"base_url": "http://box:1/v1", "model": "m"}


def test_tracker_and_hud_rows(cascade):
    seen = []
    models.TRACKER.listeners.append(seen.append)
    try:
        with models.TRACKER.run("deepseek", "deepseek-flash", "morning brief"):
            rows = models.rows()
            active = [r for r in rows if r[4]]
            assert active == [["DEEPSEEK", "MORNING BRIEF", 1, "WORKING", True]]
            assert models.mind().startswith("DEEPSEEK")
        assert not [r for r in models.rows() if r[4]]
        assert models.mind() == "IDLE · LAST DEEPSEEK"
        assert len(models.rows()) == 4
        assert models.rows()[-1][0] == "CLAUDE"
    finally:
        models.TRACKER.listeners.remove(seen.append)
    assert seen[0]["active"]["rung"] == "deepseek" and seen[-1]["active"] is None


def test_parse_json():
    assert models.parse_json('noise ```json\n{"a": [1, 2]}\n``` tail') == {"a": [1, 2]}
    assert models.parse_json('plan: {"steps": []} thanks') == {"steps": []}
    assert models.parse_json("no json here") is None
    assert json.dumps(models.parse_json("[1, {\"x\": 2}]")) == '[1, {"x": 2}]'


def test_task_brain_falls_back_to_the_other_cheap_models(cascade, monkeypatch):
    from core import gemini
    from core.tasks import brain

    monkeypatch.setattr(gemini, "api_key", lambda *a, **k: "")
    monkeypatch.setattr(gemini, "_provider_rungs", lambda tier: ())
    seen = []
    replies = {"deepseek": {"text": "brief ready", "calls": []}}
    monkeypatch.setattr(models.Cascade, "_ask", fake_ask(replies, seen))
    assert brain.ask("sys", [{"role": "user", "text": "morning brief"}], None)["text"] == "brief ready"
    assert seen == ["deepseek"]
    cascade["up"] = set()
    with pytest.raises(brain.NoModel) as err:
        brain.ask("sys", [{"role": "user", "text": "x"}], None)
    assert not err.value.transient
    with pytest.raises(brain.NoModel):
        brain.ask("sys", [{"role": "user", "text": "x"}], None, alone=False)

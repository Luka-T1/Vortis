from providers.llm_openai import _gemini_signatures, _ToolCallBuffer, _SKIP_SIG
from providers.engine_pipeline import _tool_entry
from providers.base import FunctionCall


def _msg(extra=None):
    tc = {"id": "a", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    if extra:
        tc["extra_content"] = extra
    return [{"role": "assistant", "content": None, "tool_calls": [tc]}]


def test_missing_signature_gets_placeholder():
    out = _gemini_signatures(_msg())
    assert out[0]["tool_calls"][0]["extra_content"]["google"]["thought_signature"] == _SKIP_SIG


def test_real_signature_kept():
    extra = {"google": {"thought_signature": "abc"}}
    out = _gemini_signatures(_msg(extra))
    assert out[0]["tool_calls"][0]["extra_content"] == extra


def test_buffer_captures_extra_content():
    buf = _ToolCallBuffer()
    extra = {"google": {"thought_signature": "xyz"}}
    buf.feed([{"index": 0, "id": "c1", "function": {"name": "f", "arguments": "{}"},
               "extra_content": extra}])
    call = buf.drain()[0]
    assert call.extra == extra
    assert _tool_entry(call)["extra_content"] == extra


def test_entry_without_extra_has_no_key():
    assert "extra_content" not in _tool_entry(FunctionCall(id="1", name="f", args={}))

from core import runlog

MARK = "ZXQ-SECRET-MARKER-9917"


def _written(tmp_path, *lines):
    stream = runlog.RotatingStream(tmp_path / "t.log")
    for line in lines:
        print(line, file=stream)
    stream.flush()
    return (tmp_path / "t.log").read_text(encoding="utf-8")


def test_tool_call_and_result_lines_hold_no_contents(tmp_path):
    args = {"receiver": "Mama", "message_text": f"hello {MARK}", "n": 3}
    out = _written(tmp_path,
                   runlog.tool_call_line("send_message", args),
                   runlog.tool_result_line("send_message", 12.4, f"sent {MARK}", True))
    assert MARK not in out and "Mama" not in out
    assert "send_message" in out and "message_text=" in out and "12 ms" in out and "ok" in out


def test_error_result_keeps_class_and_reason(tmp_path):
    out = _written(tmp_path, runlog.tool_result_line(
        "x", 5, "Tool 'x' failed: TimeoutError: connect timed out", False))
    assert "error" in out and "TimeoutError" in out and "connect timed out" in out


def test_old_style_lines_are_scrubbed_centrally(tmp_path):
    out = _written(
        tmp_path,
        f"[JARVIS] 🔧 type_text  {{'text': '{MARK}', 'x': 1}}",
        f"[JARVIS] 📤 type_text (40 ms) → typed {MARK}",
        f"[WebSearch] 🔍 mode='news'  query='{MARK}'",
        f"[WebSearch] news: {MARK}",
        f"[Browser] {MARK} page text",
        f"[Browser] status=ok opened=https://example.com/s?q={MARK}",
        f"[Memory] 💾 save_memory: notes/x = {MARK}",
        f"[Memory] 📝 Session saved (2026-01-01): {MARK}")
    assert MARK not in out
    assert "type_text" in out and "text=" in out
    assert "https://example.com/s" in out


def test_api_error_lines_stay_readable(tmp_path):
    lines = ["[Tasks] gemini-3.5-flash failed: 429 RESOURCE_EXHAUSTED. quota exceeded",
             "[Tasks] gemini-3.8-flash failed: 504 DEADLINE_EXCEEDED. Deadline expired"]
    assert _written(tmp_path, *lines).splitlines() == lines

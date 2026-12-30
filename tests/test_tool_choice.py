"""The tool-choice bench: its requests name real tools, it scores right and runs nothing."""
from __future__ import annotations

import asyncio
import contextlib
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace as NS

from core.evalset import tool_choice as T

ROOT = Path(__file__).resolve().parents[1]


def _case(*want):
    return T.Case("sr", "x", want)


def test_the_first_tool_decides():
    assert T.right(_case("open_app"), ("open_app",))
    assert not T.right(_case("open_app"), ("web_search", "open_app"))
    assert not T.right(_case("open_app"), ())
    assert T.right(_case(T.NONE), ())
    assert not T.right(_case(T.NONE), ("shutdown",))


def test_a_silent_note_does_not_count_against_the_model():
    assert T.right(_case("open_app"), ("save_memory", "open_app"))
    assert T.right(_case(T.NONE), ("save_memory",))
    assert T.right(_case("save_memory"), ("save_memory",))


def test_requests_are_unique_and_cover_both_languages():
    texts = [c.text for c in T.CASES]
    assert len(texts) == len(set(texts)) >= 100
    assert {"sr", "en", "de"} <= {c.lang for c in T.CASES}
    assert sum(T.NONE in c.want for c in T.CASES) >= 8


def _session(messages):
    async def receive():
        for m in messages:
            yield m
    return NS(receive=receive)


def _run(script, cases, **kw):
    sent = []

    @contextlib.asynccontextmanager
    async def connect():
        step = script.pop(0)
        if isinstance(step, Exception):
            raise step
        yield _session(step)

    async def send(session, text):
        sent.append(text)

    rows = asyncio.run(T.run(cases, connect, send, workers=1, pause=0, **kw))
    return rows, sent


CALL = NS(tool_call=NS(function_calls=[NS(name="open_app")]), server_content=None)
DONE = NS(tool_call=None, server_content=NS(turn_complete=True))


def test_every_request_gets_its_own_session():
    rows, sent = _run([[CALL], [DONE]], [_case("open_app"), _case("open_app")])
    assert [r.got for r in rows] == [("open_app",), ()]
    assert [r.ok for r in rows] == [True, False] and len(sent) == 2


def test_a_dropped_connection_is_no_answer_and_not_a_wrong_one():
    rows, _ = _run([OSError("quota"), OSError("quota"), OSError("x"), [CALL]], [_case("open_app"), _case("open_app")])
    assert rows[0].error and rows[1].ok
    rep = T.report(rows, "m")
    assert (rep["passed"], rep["answered"], rep["no_answer"]) == (1, 1, 1)
    assert "1/1" in T.summary(rep) and "Bez odgovora" in T.summary(rep)


def test_nothing_measured_is_not_a_score():
    rep = T.report([T.Row(_case("a"), error="e")], "m")
    assert "%" not in T.summary(rep)


def test_the_real_tool_list_has_every_expected_tool(tmp_path):
    """In a process of its own: app_config swaps the home folder and loads the whole app."""
    code = ("import sys, types; from pathlib import Path\n"
            # Without tkinter, mouseinfo ends the process on Linux.
            "sys.modules['mouseinfo'] = types.ModuleType('mouseinfo')\n"
            "import tests.conftest\n"
            "from core.evalset import tool_choice as T\n"
            "cfg, tools = T.app_config(Path(sys.argv[1]))\n"
            "bad = sorted({w for c in T.CASES for w in c.want if w} - tools)\n"
            "assert 'Vortis' in cfg.system_instruction\n"
            "print('MISSING', bad, len(tools))\n")
    out = subprocess.run([sys.executable, "-c", code, str(tmp_path)], cwd=ROOT, capture_output=True, text=True,
                         encoding="utf-8", errors="replace", timeout=110,
                         env={**os.environ, "QT_QPA_PLATFORM": "offscreen", "PYTHONIOENCODING": "utf-8"})
    assert "MISSING []" in out.stdout, out.stdout[-600:] + out.stderr[-1500:]

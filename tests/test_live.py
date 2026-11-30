import math

import pytest

from core import live, safe_expr, visual


def test_expression_whitelist():
    f = safe_expr.compile_expr("sin(t)*2 + x^2", ("x", "t"))
    assert f(x=3.0, t=0.0) == pytest.approx(9.0)
    for bad in ("__import__('os')", "open('x')", "x.real", "[1][0]", "9**9**9", "lambda: 1", "t if t else x"):
        with pytest.raises(ValueError):
            safe_expr.compile_expr(bad)


def test_analyze_rising_series():
    t = list(range(60))
    y = [2.0 * i + 1 for i in t]
    a = live.analyze(t, y)
    assert a["slope"] == pytest.approx(2.0)
    assert a["forecast"] == pytest.approx(y[-1] + 20.0)
    assert live.trend(a, 60) == "rising"


def test_analyze_finds_jump_and_period():
    t = [i * 0.5 for i in range(120)]
    y = [math.sin(2 * math.pi * x / 8.0) for x in t]
    assert live.analyze(t, y)["period"] == pytest.approx(8.0, rel=0.15)
    y2 = [1.0 + 0.01 * (i % 3) for i in range(60)]
    y2[45] = 9.0
    assert 45 in live.analyze(list(range(60)), y2)["anomalies"]


def test_steady_and_empty():
    assert live.analyze([], [])["n"] == 0
    a = live.analyze(list(range(30)), [5.0] * 30)
    assert live.trend(a, 30) == "steady"


def test_expression_feed_and_render():
    item = live.Live("expr:sin(t); cos(t)", "Waves", interval=0.5, window=40)
    for i in range(40):
        item.tick(i * 0.5)
    assert set(item.v) == {"sin(t)", "cos(t)"}
    markup = item.render()
    assert markup.count("<path") >= 4 and "Waves" in markup and "<svg" in markup
    assert "sin(t)" in item.report()


def test_feed_errors():
    with pytest.raises(ValueError):
        live.Feed("nonsense")
    with pytest.raises(ValueError):
        live.Feed("file:C:/definitely/not/here.csv")


def test_file_feed(tmp_path):
    p = tmp_path / "log.csv"
    p.write_text("1,2\n3.5,4.5\n", encoding="utf-8")
    assert live.Feed(f"file:{p}").read(0.0) == {"col 1": 3.5, "col 2": 4.5}


def test_function_spec():
    spec = visual.function_spec("sin(x); x^2", -3, 3, points=50)
    assert len(spec["series"]) == 2 and len(spec["series"][0]["x"]) == 50
    with pytest.raises(ValueError):
        visual.function_spec("x", 5, 1)
    with pytest.raises(ValueError):
        visual.function_spec("", 0, 1)


def test_nested_powers_fail_fast():
    import time

    start = time.monotonic()
    for text in ("(((9**64)**64)**64)**64", "((((floor(9)**64)**64)**64)**64)"):
        with pytest.raises(OverflowError):
            safe_expr.compile_expr(text, ())()
    assert time.monotonic() - start < 1.0
    assert safe_expr.compile_expr("2**10 + 7 // 2", ())() == 1027.0

import pytest

from core.solve import solve

pytest.importorskip("sympy")


@pytest.mark.parametrize("request_, said", [
    ({"action": "solve", "expression": "x^2 - 5x + 6 = 0"}, "x1 = 2; x2 = 3"),
    ({"action": "solve", "expression": "sin(x) = 1/2"}, "plus k * 2*pi"),
    ({"action": "integral", "expression": "x^2", "from": "0", "to": "3"}, "9"),
    ({"action": "limit", "expression": "sin(x)/x", "point": "0"}, "1"),
    ({"action": "ode", "expression": "y'' - 3y' + 2y = e^(3x)", "conditions": "y(0)=1; y'(0)=0",
      "language": "sr"}, "- 4*exp(x) + 5)*exp(x)/2"),
])
def test_exact_and_checked(request_, said):
    got = solve(request_)
    assert got["ok"] and said in got["say"] and got["checked"] is True


@pytest.mark.parametrize("text", ["__import__('os')", "9^9^9", "open(x)", "(1).real"])
def test_refuses_what_is_not_mathematics(text):
    assert not solve({"action": "calculate", "expression": text})["ok"]


def test_plugin_shows_formulas_and_speaks_the_result():
    from plugins import solve_math

    shown = []

    class Player:
        def show_content(self, title, text):
            shown.append(text)

    said = solve_math.run({"action": "function", "expression": "x^3-3x"}, Player())
    assert "maximum (-1, 2)" in said or "maksimum (-1, 2)" in said
    assert "```chart" in shown[0] and "$$" in shown[0]

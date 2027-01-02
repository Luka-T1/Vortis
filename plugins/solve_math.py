PLUGIN = {
    "name": "solve_math",
    "description": (
        "Solve a maths problem exactly in about two seconds and show the result, the steps and the graph on screen. "
        "Use this FIRST for every maths question that can be written as an expression, also in study and work mode; "
        "never send those to specialist or deep_think. Write the problem in plain notation: x^2, sqrt(x), sin(x), "
        "e^(3x), ln(x), pi, oo. Actions: solve (equation, inequality, or a system separated by ;), derivative, "
        "integral, limit, ode (y'' - 3y' + 2y = e^(3x), with conditions), matrix ([[2,1],[1,2]]), simplify, factor, "
        "expand, calculate, function (zeros, extrema and graph). Say the returned result in one short sentence "
        "without changing it. For word problems first write the equation yourself."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "enum": ["solve", "derivative", "integral", "limit", "ode", "matrix",
                                                  "simplify", "factor", "expand", "calculate", "function"]},
            "expression": {"type": "STRING", "description": "The expression or equation"},
            "variable": {"type": "STRING", "description": "The variable, default x"},
            "lower": {"type": "STRING", "description": "For integral: lower bound"},
            "upper": {"type": "STRING", "description": "For integral: upper bound"},
            "point": {"type": "STRING", "description": "For limit: where; for derivative: value at this point"},
            "order": {"type": "INTEGER", "description": "For derivative: order, default 1"},
            "conditions": {"type": "STRING", "description": "For ode: y(0)=1; y'(0)=0"},
            "graph_from": {"type": "STRING", "description": "Left end of the graph"},
            "graph_to": {"type": "STRING", "description": "Right end of the graph"},
        },
        "required": ["action", "expression"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import session_rules, solve

    get = lambda key: str(parameters.get(key) if parameters.get(key) is not None else "").strip()
    serbian = session_rules.is_serbian()
    request = {"action": get("action").lower(), "expression": get("expression"), "variable": get("variable"),
               "from": get("lower"), "to": get("upper"), "point": get("point"), "order": get("order"),
               "conditions": get("conditions"), "language": "sr" if serbian else "en"}
    if get("graph_from") and get("graph_to"):
        request["span"] = [get("graph_from"), get("graph_to")]
    got = solve.solve(request)
    if not got.get("ok"):
        return (f"Not solved: {got.get('why')}. Correct the notation and call solve_math once more, or use "
                "specialist if it cannot be written as an expression. Do not guess the result.")
    if player:
        player.show_content("Matematika" if serbian else "Mathematics", got["text"])
    return f"Result: {got['say']}. {got['note']} The steps are on the screen."

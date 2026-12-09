from __future__ import annotations

import ast
import math
import random

FUNCS = {
    "sin": math.sin, "cos": math.cos, "tan": math.tan, "exp": math.exp, "log": math.log,
    "log10": math.log10, "sqrt": math.sqrt, "abs": abs, "atan": math.atan, "tanh": math.tanh,
    "sinh": math.sinh, "cosh": math.cosh, "floor": lambda v: float(math.floor(v)), "min": min, "max": max,
    "random": random.random, "noise": lambda a=1.0: random.gauss(0.0, a),
}
CONSTS = {"pi": math.pi, "e": math.e}
OPS = (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod, ast.FloorDiv)
MAX_LEN = 200


UNICODE = {"²": "^2", "³": "^3", "⁴": "^4", "·": "*", "×": "*", "÷": "/", "−": "-", "–": "-",
           "√": "sqrt", "π": "pi", "≈": "="}


def normalize(text: str) -> str:
    text = str(text or "").strip()
    for k, v in UNICODE.items():
        text = text.replace(k, v)
    return text


def compile_expr(text: str, names: tuple[str, ...] = ("x", "t")):
    text = normalize(text).replace("^", "**")
    if not text or len(text) > MAX_LEN:
        raise ValueError("empty or too long expression")
    tree = ast.parse(text, mode="eval")
    for node in ast.walk(tree):
        if isinstance(node, ast.Expression | ast.Load | ast.operator | ast.unaryop):
            if isinstance(node, ast.operator) and not isinstance(node, OPS):
                raise ValueError("operator not allowed")
            continue
        if isinstance(node, ast.BinOp):
            if isinstance(node.op, ast.Pow) and not (
                    isinstance(node.right, ast.Name)
                    or (isinstance(node.right, ast.Constant) and abs(node.right.value) <= 64)
                    or (isinstance(node.right, ast.UnaryOp) and isinstance(node.right.operand, ast.Constant)
                        and abs(node.right.operand.value) <= 64)):
                raise ValueError("exponent too large")
            continue
        if isinstance(node, ast.UnaryOp):
            continue
        if isinstance(node, ast.Constant) and isinstance(node.value, int | float):
            continue
        if isinstance(node, ast.Name) and (node.id in FUNCS or node.id in CONSTS or node.id in names):
            continue
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCS \
                and not node.keywords:
            continue
        raise ValueError(f"not allowed: {type(node).__name__}")
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            node.value = float(node.value)
    code = compile(tree, "<expr>", "eval")

    def run(**values) -> float:
        scope = {"__builtins__": {}, **FUNCS, **CONSTS, **values}
        return float(eval(code, scope))

    return run

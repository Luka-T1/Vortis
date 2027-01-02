import json
import re

import sympy as sp
from sympy.parsing.sympy_parser import (
    convert_xor,
    implicit_multiplication_application,
    parse_expr,
    standard_transformations,
)

TR = standard_transformations + (convert_xor, implicit_multiplication_application)
WORDS = {
    "sin": sp.sin, "cos": sp.cos, "tan": sp.tan, "tg": sp.tan, "cot": sp.cot, "ctg": sp.cot, "sec": sp.sec,
    "csc": sp.csc, "asin": sp.asin, "arcsin": sp.asin, "acos": sp.acos, "arccos": sp.acos, "atan": sp.atan,
    "arctan": sp.atan, "arctg": sp.atan, "sinh": sp.sinh, "cosh": sp.cosh, "tanh": sp.tanh, "exp": sp.exp,
    "ln": sp.log, "log": sp.log, "log10": lambda v: sp.log(v, 10), "log2": lambda v: sp.log(v, 2),
    "sqrt": sp.sqrt, "cbrt": sp.cbrt, "abs": sp.Abs, "pi": sp.pi, "e": sp.E, "i": sp.I, "oo": sp.oo,
    "inf": sp.oo, "infinity": sp.oo, "factorial": sp.factorial, "binomial": sp.binomial, "gamma": sp.gamma,
    "sign": sp.sign, "erf": sp.erf,
}
GREEK = ("alpha", "beta", "theta", "phi", "omega", "lambda", "mu", "sigma", "tau", "rho", "epsilon", "delta")
TEXT = {
    "en": {"given": "Given", "steps": "Steps", "result": "Result", "check": "Check", "graph": "Graph",
           "ok": "Verified by substitution.", "okn": "Verified numerically.", "bad": "The check did not confirm this result.",
           "nochk": "This result was not checked separately.", "none": "no solution", "nolim": "the limit does not exist",
           "near": "Real solutions found numerically for x between -100 and 100", "period": "k is any integer",
           "zero": "Move everything to one side", "fact": "Factor", "disc": "Discriminant", "deriv": "Derivative",
           "order": "derivative", "anti": "Antiderivative", "bounds": "Put in the bounds", "char": "Characteristic equation",
           "roots": "Roots", "hom": "Homogeneous solution", "gen": "General solution", "const": "Constants from the conditions",
           "det": "Determinant", "inv": "Inverse", "eig": "Eigenvalues", "vec": "Eigenvectors", "rank": "Rank",
           "left": "From the left", "right": "From the right", "zeros": "Zeros", "extrema": "Stationary points",
           "min": "minimum", "max": "maximum", "inflect": "stationary point", "about": "approximately",
           "sol": "Solution", "const1": "plus any constant C", "domain": "All numbers satisfy it"},
    "sr": {"given": "Zadato", "steps": "Postupak", "result": "Rezultat", "check": "Provera", "graph": "Grafik",
           "ok": "Provereno zamenom u zadatak.", "okn": "Provereno numerički.", "bad": "Provera nije potvrdila rezultat.",
           "nochk": "Rezultat nije posebno proveren.", "none": "nema rešenja", "nolim": "granična vrednost ne postoji",
           "near": "Realna rešenja nađena numerički za x između -100 i 100", "period": "k je bilo koji ceo broj",
           "zero": "Sve na jednu stranu", "fact": "Rastavljanje na činioce", "disc": "Diskriminanta", "deriv": "Izvod",
           "order": "izvod", "anti": "Primitivna funkcija", "bounds": "Zamena granica", "char": "Karakteristična jednačina",
           "roots": "Koreni", "hom": "Homogeno rešenje", "gen": "Opšte rešenje", "const": "Konstante iz uslova",
           "det": "Determinanta", "inv": "Inverzna matrica", "eig": "Sopstvene vrednosti", "vec": "Sopstveni vektori",
           "rank": "Rang", "left": "Sleva", "right": "Zdesna", "zeros": "Nule", "extrema": "Stacionarne tačke",
           "min": "minimum", "max": "maksimum", "inflect": "stacionarna tačka", "about": "približno",
           "sol": "Rešenje", "const1": "plus proizvoljna konstanta C", "domain": "Važi za sve brojeve"},
}
SWAPS = {"²": "^2", "³": "^3", "⁴": "^4", "·": "*", "×": "*", "÷": "/", "−": "-", "–": "-", "√": "sqrt", "π": "pi",
         "∞": "oo", "≤": "<=", "≥": ">=", "’": "'", "′": "'", "″": "''", "“": "''", "”": "''", '"': "''", "λ": "lambda_",
         "θ": "theta", "ω": "omega", "α": "alpha", "β": "beta", "φ": "phi"}


class Bad(ValueError):
    pass


def clean(text):
    text = str(text or "").strip()
    for k, v in SWAPS.items():
        text = text.replace(k, v)
    if len(text) > 600:
        raise Bad("the expression is too long")
    if not re.fullmatch(r"[0-9A-Za-z_+\-*/^().,' =<>\[\]\s!;]*", text) or "__" in text or re.search(r"\.\s*[A-Za-z_]", text):
        raise Bad("the expression holds characters that are not mathematics")
    return re.sub(r"\blambda\b", "lambda_", text)


def expr(text, **extra):
    text = clean(text)
    if not text:
        raise Bad("an expression is missing")
    names = dict(WORDS)
    for g in GREEK:
        names.setdefault(g + "_" if g == "lambda" else g, sp.Symbol(g, real=True))
    for word in set(re.findall(r"[A-Za-z_][A-Za-z_0-9]*", text)):
        if word in extra or word in names:
            continue
        if re.fullmatch(r"[A-Za-z](_?\d+)?", word):
            names[word] = sp.Symbol(word, real=True)
        elif len(word) <= 3 and word.isalpha():
            for c in word:
                names.setdefault(c, sp.Symbol(c, real=True))
        else:
            raise Bad(f"unknown name: {word}")
    names.update(extra)
    powers = re.findall(r"(?:\^|\*\*)\s*\(?\s*(\d+)", text)
    if any(int(p) > 400 for p in powers) or re.search(r"\d\s*(?:\^|\*\*)\s*\(?\s*\d+\s*\)?\s*(?:\^|\*\*)\s*\d", text) or re.search(r"\d{5,}\s*!|(?:\^|\*\*)[^+\-*/]*(?:\^|\*\*)\s*\d{3,}", text):
        raise Bad("the numbers are too large")
    try:
        out = parse_expr(text, local_dict=names, transformations=TR, evaluate=True)
    except Bad:
        raise
    except Exception as e:
        raise Bad(f"could not read {text!r}: {type(e).__name__}") from e
    return sp.nsimplify(out, rational=True) if isinstance(out, sp.Expr) and out.has(sp.Float) else out


def relation(text, **extra):
    m = re.fullmatch(r"(.*?)(<=|>=|=|<|>)(.*)", clean(text), re.S)
    if not m:
        return sp.Eq(expr(text, **extra), 0, evaluate=False)
    kind = {"=": sp.Eq, "<": sp.Lt, ">": sp.Gt, "<=": sp.Le, ">=": sp.Ge}[m.group(2)]
    return kind(expr(m.group(1), **extra), expr(m.group(3), **extra), evaluate=False)


def parts(text):
    return [p.strip() for p in str(text or "").split(";") if p.strip()]


def tex(v):
    return sp.latex(v, ln_notation=True)


def near(v):
    try:
        n = sp.N(v, 8)
        if n.is_number and not v.is_Integer and not (v.is_Rational and v.q in (2, 4, 5, 10)) and n.is_finite:
            re_, im = n.as_real_imag()
            return f"{float(re_):.6g}" + (f" {'+' if im > 0 else '-'} {abs(float(im)):.6g}i" if abs(im) > 1e-12 else "")
    except (TypeError, ValueError, AttributeError):
        pass
    return ""


def variable(given, *exprs):
    free = sorted(set().union(*[e.free_symbols for e in exprs]), key=str)
    for s in free:
        if given and str(s) == given:
            return s
    for want in ("x", "t", "y", "z"):
        for s in free:
            if str(s) == want:
                return s
    return free[0] if free else sp.Symbol(given or "x", real=True)


def sample(fn, var, a, b, n=181):
    f = sp.lambdify(var, fn, "mpmath")
    xs, ys = [], []
    for i in range(n):
        x = a + (b - a) * i / (n - 1)
        try:
            y = complex(f(x))
            y = y.real if abs(y.imag) < 1e-9 and abs(y.real) < 1e12 else None
        except Exception:
            y = None
        xs.append(round(x, 6))
        ys.append(None if y is None or y != y else y)
    real = sorted(v for v in ys if v is not None)
    if len(real) < 5:
        return None
    lo, hi = real[len(real) // 20], real[-1 - len(real) // 20]
    room = 3 * max(hi - lo, 1e-9)
    return xs, [None if v is None or v < lo - room or v > hi + room else float(f"{v:.6g}") for v in ys]


def chart(title, fns, var, a, b, points=()):
    series = []
    for name, fn in fns:
        if fn.free_symbols - {var}:
            continue
        got = sample(fn, var, a, b)
        if got:
            series.append({"name": name, "x": got[0], "y": got[1]})
    if not series:
        return None
    dots = [(x, y) for x, y in points if a <= x <= b]
    if dots:
        series.append({"name": "", "type": "scatter", "x": [d[0] for d in dots], "y": [d[1] for d in dots]})
    return {"type": "line", "title": title, "x_label": str(var), "y_label": "", "series": series}


def span(points, given):
    if given:
        return given
    pts = [p for p in points if abs(p) < 1e6]
    if not pts:
        return (-5.0, 5.0)
    lo, hi = min(pts), max(pts)
    pad = max(2.0, (hi - lo) * 0.6)
    return (lo - pad, hi + pad)


def reals(values):
    out = []
    for v in values:
        try:
            n = complex(sp.N(v))
        except (TypeError, ValueError):
            continue
        if abs(n.imag) < 1e-9:
            out.append(n.real)
    return sorted(out)


class Sheet:
    def __init__(self, lang):
        self.t, self.steps, self.given, self.result, self.say = TEXT[lang], [], [], [], []
        self.chart, self.checked = None, None

    def step(self, label, *maths):
        self.steps.append((self.t.get(label, label), maths))

    def answer(self, maths, spoken, value=None):
        n = near(value) if value is not None else ""
        self.result.append(maths + (rf" \approx {n}" if n else ""))
        self.say.append(spoken + (f", {self.t['about']} {n}" if n else ""))

    def out(self, numeric=False):
        t = self.t
        rows = [f"## {t['given']}"] + [f"$${m}$$" for m in self.given]
        rows += [f"## {t['result']}"] + [f"$${m}$$" for m in self.result]
        if self.chart:
            rows += ["```chart", json.dumps(self.chart, ensure_ascii=False), "```"]
        if self.steps:
            rows.append(f"## {t['steps']}")
            for i, (label, maths) in enumerate(self.steps, 1):
                rows.append(f"{i}. {label}")
                rows += [f"$${m}$$" for m in maths]
        note = t["nochk"] if self.checked is None else t["bad"] if not self.checked else t["okn"] if numeric else t["ok"]
        rows += [f"## {t['check']}", note]
        return {"ok": True, "text": "\n".join(rows), "say": spoken("; ".join(self.say)), "checked": self.checked, "note": note}


def spoken(text):
    for a, b in ((r"\*\*", "^"), (r"\blog\(", "ln("), (r"\bE\b", "e"), (r"\bI\b", "i"), (r"\boo\b", "infinity"),
                 (r"\b\(?(-?)oo\b", r"\1infinity")):
        text = re.sub(a, b, text)
    return text


def zero(e):
    try:
        if sp.simplify(e) == 0:
            return True
        free = sorted(e.free_symbols, key=str)
        for k in (sp.Rational(3, 7), sp.Rational(11, 9)):
            v = complex(sp.N(e.subs({s: k + i for i, s in enumerate(free)}), 20))
            if v != v or abs(v) > 1e-9:
                return False
        return True
    except Exception:
        return False


def do_solve(q, s):
    rels = [relation(p) for p in parts(q["expression"])]
    if not rels:
        raise Bad("an equation is missing")
    s.given = [tex(r) for r in rels]
    if len(rels) > 1:
        unknowns = [sp.Symbol(v, real=True) for v in re.split(r"[,\s;]+", q["variable"]) if v] \
            or sorted(set().union(*[r.free_symbols for r in rels]), key=str)
        found = sp.solve(rels, unknowns, dict=True)
        if not found:
            s.result, s.say, s.checked = [rf"\text{{{s.t['none']}}}"], [s.t["none"]], None
            return
        for sol in found[:6]:
            s.result.append(r",\quad ".join(f"{tex(k)} = {tex(v)}" + (rf" \approx {near(v)}" if near(v) else "")
                                            for k, v in sol.items()))
            s.say.append(", ".join(f"{k} = {near(v) or v}" for k, v in sol.items()))
        s.checked = all(zero((r.lhs - r.rhs).subs(sol)) for r in rels for sol in found if isinstance(r, sp.Eq))
        return
    rel = rels[0]
    x = variable(q["variable"], rel.lhs, rel.rhs)
    f = sp.expand(rel.lhs - rel.rhs)
    if not isinstance(rel, sp.Eq):
        got = sp.solveset(rel, x, sp.S.Reals)
        s.step("zero", tex(rel.func(f, 0, evaluate=False)))
        factored = sp.factor(f)
        if factored != f:
            s.step("fact", tex(rel.func(factored, 0, evaluate=False)))
        if got == sp.S.Reals:
            s.result, s.say = [rf"{tex(x)} \in \mathbb{{R}}"], [s.t["domain"]]
        elif got == sp.S.EmptySet:
            s.result, s.say = [rf"\text{{{s.t['none']}}}"], [s.t["none"]]
        else:
            s.result, s.say = [rf"{tex(x)} \in {tex(got)}"], [str(got.as_relational(x)).replace("&", "and").replace("|", "or")]
        s.checked = agrees(rel, got, x)
        s.chart = chart(f"{f}", [(str(f), f)], x, *span(reals(edges(got)), q["span"]),
                        points=[(p, 0.0) for p in reals(edges(got))])
        return
    if rel.rhs != 0:
        s.step("zero", tex(sp.Eq(f, 0, evaluate=False)))
    poly = f.as_poly(x) if f.is_polynomial(x) else None
    if poly and poly.degree() == 2:
        a, b, c = poly.all_coeffs()
        d = sp.simplify(b * b - 4 * a * c)
        s.step("disc", rf"D = b^2 - 4ac = ({tex(b)})^2 - 4 \cdot ({tex(a)}) \cdot ({tex(c)}) = {tex(d)}",
               rf"{tex(x)}_{{1,2}} = \frac{{-b \pm \sqrt{{D}}}}{{2a}} = \frac{{{tex(-b)} \pm {tex(sp.sqrt(d))}}}{{{tex(2 * a)}}}")
    factored = sp.factor(f)
    if factored != f and factored.is_Mul:
        s.step("fact", tex(sp.Eq(factored, 0, evaluate=False)))
    z = sp.Symbol(str(x))
    roots = []
    exact = True
    try:
        roots = [r for r in sp.solve(f.subs(x, z), z) if isinstance(r, sp.Expr)]
    except NotImplementedError:
        pass
    if not roots or any(r.has(sp.CRootOf) for r in roots):
        exact = False
        roots = numeric_roots(f, x)
        s.step("near")
    if f.is_zero:
        s.result, s.say, s.checked = [rf"{tex(x)} \in \mathbb{{R}}"], [s.t["domain"]], True
        return
    if not roots:
        s.result, s.say = [rf"\text{{{s.t['none']}}}"], [s.t["none"]]
        return
    turn = sp.periodicity(f, x) if exact and f.has(sp.sin, sp.cos, sp.tan, sp.cot) else None
    if turn:
        s.step("period")
    for i, r in enumerate(roots[:8], 1):
        r = sp.simplify(r)
        name = f"{tex(x)}_{{{i}}}" if len(roots) > 1 else tex(x)
        spoken = f"{x}{i if len(roots) > 1 else ''} = {near(r) if len(str(r)) > 24 and near(r) else r}"
        s.answer(f"{name} {'=' if exact else chr(92) + 'approx'} {tex(r)}", spoken,
                 r if exact and len(str(r)) <= 24 else None)
        if turn:
            s.result[-1] += rf" \quad (+\, {tex(turn)}\, k)"
            s.say[-1] += f", plus k * {turn}"
    s.checked = all(zero(f.subs(x, r)) if exact else abs(complex(sp.N(f.subs(x, r)))) < 1e-6 for r in roots)
    marks = reals(roots)
    s.chart = chart(str(f), [(str(f), f)], x, *span(marks, q["span"]), points=[(m, 0.0) for m in marks])


def edges(got):
    try:
        return [p for p in got.boundary if p.is_finite][:20]
    except (TypeError, AttributeError, NotImplementedError):
        return []


def agrees(rel, got, x):
    try:
        for k in range(-24, 25):
            p = sp.Rational(k, 3) + sp.Rational(1, 17)
            left = sp.N((rel.lhs - rel.rhs).subs(x, p))
            if not left.is_real:
                continue
            if bool(rel.func(left, 0)) != bool(got.contains(p)):
                return False
        return True
    except Exception:
        return None


def numeric_roots(f, x):
    import mpmath

    fn, out = sp.lambdify(x, f, "mpmath"), []
    prev = None
    for k in range(-2000, 2001):
        p = k / 20 + 0.0007
        try:
            v = fn(p)
            v = float(v.real) if abs(getattr(v, "imag", 0)) < 1e-9 else None
        except Exception:
            v = None
        if v is not None and prev is not None and v * prev[1] < 0:
            try:
                r = mpmath.findroot(fn, (prev[0], p), solver="anderson")
                if abs(fn(r)) < 1e-8:
                    out.append(sp.Float(str(mpmath.nstr(r, 10)), 10))
            except Exception:
                pass
        prev = (p, v) if v is not None else None
    return out[:8]


def do_derivative(q, s):
    f = expr(q["expression"])
    x, n = variable(q["variable"], f), max(1, min(6, int(q["order"] or 1)))
    dash = rf"\frac{{d^{{{n}}}}}{{d{tex(x)}^{{{n}}}}}" if n > 1 else rf"\frac{{d}}{{d{tex(x)}}}"
    s.given = [rf"{dash}\left({tex(f)}\right)"]
    terms = sp.Add.make_args(f)
    if n == 1 and 1 < len(terms) <= 6:
        s.step("deriv", *[rf"{dash}\left({tex(u)}\right) = {tex(sp.diff(u, x))}" for u in terms])
    cur = f
    for i in range(1, n + 1):
        cur = sp.diff(cur, x)
        if n > 1:
            s.step(f"{i}. {s.t['order']}", tex(sp.simplify(cur)))
    best = min((cur, sp.simplify(cur), sp.factor(cur)), key=sp.count_ops)
    s.answer(f"f^{{{'(' + str(n) + ')' if n > 3 else chr(39) * n}}}({tex(x)}) = {tex(best)}", f"{best}")
    at = q["point"]
    if at:
        p = expr(at)
        s.answer(rf"f^{{{'(' + str(n) + ')' if n > 3 else chr(39) * n}}}({tex(p)}) = {tex(sp.simplify(best.subs(x, p)))}",
                 f"at {x} = {p}: {sp.simplify(best.subs(x, p))}", sp.simplify(best.subs(x, p)))
    s.checked = zero(best - sp.diff(f, x, n))
    s.chart = chart(f"{f}", [("f", f), ("f" + "'" * n, best)], x, *span([], q["span"]))


def do_integral(q, s):
    f = expr(q["expression"])
    x = variable(q["variable"], f)
    F = sp.integrate(f, x)
    if not q["from"] and not q["to"]:
        s.given = [rf"\int {tex(f)}\, d{tex(x)}"]
        if F.has(sp.Integral):
            raise Bad("this integral has no closed form")
        F = min((F, sp.simplify(F)), key=sp.count_ops)
        s.result, s.say = [f"{tex(F)} + C"], [f"{F}, {s.t['const1']}"]
        s.checked = zero(sp.diff(F, x) - f)
        s.chart = chart(str(f), [("f", f), ("F", F)], x, *span([], q["span"]))
        return False
    a, b = expr(q["from"] or "0"), expr(q["to"] or "0")
    s.given = [rf"\int_{{{tex(a)}}}^{{{tex(b)}}} {tex(f)}\, d{tex(x)}"]
    whole = sp.integrate(f, (x, a, b))
    if not F.has(sp.Integral):
        s.step("anti", rf"F({tex(x)}) = {tex(F)}")
        if a.is_finite and b.is_finite:
            s.step("bounds", rf"F({tex(b)}) - F({tex(a)}) = {tex(sp.simplify(F.subs(x, b)))} - \left({tex(sp.simplify(F.subs(x, a)))}\right)")
    numeric = None
    if not (a.free_symbols | b.free_symbols | (f.free_symbols - {x})):
        try:
            numeric = sp.Integral(f, (x, a, b)).evalf(12)
        except Exception:
            numeric = None
    if whole.has(sp.Integral):
        if numeric is None or not numeric.is_number:
            raise Bad("this integral has no closed form")
        s.result, s.say = [rf"\approx {float(numeric):.8g}"], [f"{s.t['about']} {float(numeric):.6g}"]
        s.checked = None
    else:
        whole = sp.simplify(whole)
        s.answer(tex(whole), str(whole), whole)
        if whole.is_finite is not False and numeric is not None and numeric.is_number:
            s.checked = abs(complex(sp.N(whole)) - complex(numeric)) < 1e-6 * max(1, abs(complex(numeric)))
    if a.is_number and b.is_number and a.is_finite and b.is_finite:
        lo, hi = float(a), float(b)
        pad = (hi - lo) * 0.15
        s.chart = chart(str(f), [("f", f)], x, lo - pad, hi + pad)
        if s.chart:
            s.chart["fill"] = [lo, hi]
    return True


def do_limit(q, s):
    f = expr(q["expression"])
    x, p = variable(q["variable"], f), expr(q["point"] or "0")
    s.given = [rf"\lim_{{{tex(x)} \to {tex(p)}}} {tex(f)}"]
    if p.is_finite:
        left, right = sp.limit(f, x, p, "-"), sp.limit(f, x, p, "+")
        s.step("left", tex(left))
        s.step("right", tex(right))
        if left != right:
            s.result, s.say = [rf"\text{{{s.t['nolim']}}}"], [f"{s.t['nolim']}: {left} / {right}"]
        else:
            s.answer(tex(right), str(right), right)
        value = right if left == right else None
    else:
        value = sp.limit(f, x, p)
        s.answer(tex(value), str(value), value)
    try:
        if value is not None and value.is_finite:
            at = p + sp.Float("1e-7", 40) if p.is_finite else sp.Float("1e8", 40) * (1 if p == sp.oo else -1)
            s.checked = abs(complex(sp.N(f.subs(x, at), 30)) - complex(sp.N(value))) < 1e-3 * max(1, abs(complex(sp.N(value))))
    except Exception:
        s.checked = None
    mid = float(p) if p.is_finite and p.is_number else 0.0
    s.chart = chart(str(f), [("f", f)], x, *(q["span"] or ((mid - 4, mid + 4) if p.is_finite else (0.1, 40.0))))
    return True


def do_ode(q, s):
    raw = clean(q["expression"])
    dep = (re.search(r"([A-Za-z])\s*'", raw) or re.search(r"d([A-Za-z])\s*/\s*d[A-Za-z]", raw))
    dep = dep.group(1) if dep else "y"
    ind = q["variable"] if q["variable"] and q["variable"] != dep else ("t" if re.search(r"\bt\b|\dt\b", raw) else "x")
    x, y = sp.Symbol(ind, real=True), sp.Function(dep)

    def read(text, at=None):
        extra = {ind: x, dep: y(x)}
        text = re.sub(rf"d\^?(\d*)\s*{dep}\s*/\s*d\s*{ind}\^?\d*", lambda m: dep + "'" * int(m.group(1) or 1), text)
        text = re.sub(rf"\b{dep}\s*\(\s*{ind}\s*\)", dep, text)

        def dash(m):
            extra[f"D{len(m.group(1))}"] = y(x).diff(x, len(m.group(1)))
            return f" D{len(m.group(1))} "
        text = re.sub(rf"(?<![A-Za-z]){dep}\s*('+)", dash, text)
        text = re.sub(rf"(\d)\s*{dep}(?![A-Za-z])", rf"\1*{dep}", text)
        return relation(text, **extra)
    eq = read(raw)
    order = sp.ode_order(eq.lhs - eq.rhs, y(x))
    if not order:
        raise Bad("no derivative in the differential equation")
    ics, shown = {}, []
    for c in parts(q["conditions"].replace(",", ";")):
        m = re.fullmatch(rf"{dep}\s*('*)\s*\(([^)]*)\)\s*=\s*(.+)", clean(c))
        if not m:
            raise Bad(f"could not read the condition {c!r}")
        p, v, k = expr(m.group(2)), expr(m.group(3)), len(m.group(1))
        ics[y(x).diff(x, k).subs(x, p) if k else y(p)] = v
        shown.append(f"{dep}{chr(39) * k}({tex(p)}) = {tex(v)}")
    s.given = [tex(eq)] + ([r",\quad ".join(shown)] if shown else [])
    lhs = sp.expand(eq.lhs - eq.rhs)
    coeffs = [lhs.coeff(y(x).diff(x, k)) if k else lhs.coeff(y(x)) for k in range(order, -1, -1)]
    linear = all(c.is_number for c in coeffs) and coeffs[0] != 0
    if linear:
        linear = not sp.simplify(lhs - sum(c * (y(x).diff(x, k) if k else y(x))
                                           for c, k in zip(coeffs, range(order, -1, -1)))).has(y)
    if linear:
        r = sp.Symbol("r")
        ch = sum(c * r ** k for c, k in zip(coeffs, range(order, -1, -1)))
        s.step("char", tex(sp.Eq(ch, 0, evaluate=False)))
        s.step("roots", r",\quad ".join(f"r = {tex(k)}" + (rf"\;({m}\times)" if m > 1 else "") for k, m in sp.roots(ch, r).items()))
        hom = sp.dsolve(sum(c * (y(x).diff(x, k) if k else y(x)) for c, k in zip(coeffs, range(order, -1, -1))), y(x))
        s.step("hom", tex(hom))
    gen = sp.dsolve(eq, y(x))
    gens = gen if isinstance(gen, list) else [gen]
    s.step("gen", *[tex(g) for g in gens[:3]])
    sol = gens
    if ics:
        got = sp.dsolve(eq, y(x), ics=ics)
        sol = got if isinstance(got, list) else [got]
    for g in sol[:3]:
        g = sp.Eq(g.lhs, sp.simplify(g.rhs)) if g.lhs == y(x) else g
        s.result.append(tex(g))
        s.say.append(f"{dep}({ind}) = {g.rhs}" if g.lhs == y(x) else str(g))
    s.checked = all(bool(sp.checkodesol(eq, g, func=y(x))[0]) for g in sol)
    if s.checked and ics:
        for g in sol:
            if g.lhs == y(x):
                for k, v in ics.items():
                    s.checked = s.checked and zero(k.subs(y, sp.Lambda(x, g.rhs)).doit() - v)
    first = sol[0]
    if first.lhs == y(x) and not first.rhs.free_symbols - {x}:
        s.chart = chart(f"{dep}({ind})", [(f"{dep}({ind})", first.rhs)], x, *(q["span"] or (0.0, 5.0)))
    return False


def do_matrix(q, s):
    rows = re.findall(r"\[([^\[\]]+)\]", clean(q["expression"]))
    if not rows:
        rows = parts(q["expression"])
    data = [[expr(c) for c in re.split(r"[,\s]+", r.strip()) if c] for r in rows]
    if not data or len({len(r) for r in data}) != 1 or len(data) > 8 or len(data[0]) > 9:
        raise Bad("the matrix rows do not match")
    m = sp.Matrix(data)
    s.given = [rf"A = {tex(m)}"]
    if m.rows != m.cols:
        reduced, _ = m.rref()
        s.step("rank", str(m.rank()))
        s.result, s.say = [rf"\mathrm{{rref}}(A) = {tex(reduced)}"], [f"{s.t['rank']} {m.rank()}"]
        return
    d = sp.simplify(m.det())
    s.step("rank", str(m.rank()))
    s.answer(rf"\det A = {tex(d)}", f"{s.t['det']} {d}", d)
    if d != 0:
        inv = m.inv()
        s.result.append(rf"A^{{-1}} = {tex(inv)}")
        s.checked = all(zero(v) for v in (m * inv - sp.eye(m.rows)))
    if m.rows <= 4:
        if m.rows <= 3:
            try:
                for val, mult, vecs in m.eigenvects():
                    s.step("vec", rf"\lambda = {tex(val)}:\quad " + r",\; ".join(tex(sp.simplify(v)) for v in vecs))
            except Exception:
                s.steps = s.steps[:1]
        values = list(m.eigenvals())
        s.result.append(r"\lambda = " + r",\; ".join(tex(v) for v in values))
        s.say.append(f"{s.t['eig']}: " + ", ".join(near(v) or str(v) for v in values))


def do_simplify(q, s):
    f = expr(q["expression"])
    s.given = [tex(expr_raw(q["expression"]) or f)]
    if f.is_number:
        v = sp.simplify(f)
        s.answer(tex(v), str(v), v)
        s.checked = abs(complex(sp.N(v)) - complex(sp.N(f))) < 1e-9 * max(1, abs(complex(sp.N(f)))) if v.is_finite else None
        return True
    how = {"factor": sp.factor, "expand": sp.expand}.get(q["action"], sp.simplify)
    v = how(f)
    s.answer(tex(v), str(v))
    s.checked = zero(v - f)
    return False


def expr_raw(text):
    try:
        names = {c: sp.Symbol(c, real=True) for c in re.findall(r"\b[A-Za-z]\b", clean(text)) if c not in ("e", "i")}
        return parse_expr(clean(text), local_dict={**WORDS, **names}, transformations=TR, evaluate=False)
    except Exception:
        return None


def do_study(q, s):
    f = expr(q["expression"])
    x = variable(q["variable"], f)
    s.given = [rf"f({tex(x)}) = {tex(f)}"]
    d = sp.simplify(sp.diff(f, x))
    dd = sp.diff(d, x)
    s.step("deriv", rf"f'({tex(x)}) = {tex(d)}", rf"f''({tex(x)}) = {tex(sp.simplify(dd))}")
    marks = []
    found = {}
    for key, fn in (("zeros", f), ("extrema", d)):
        try:
            got = sp.solveset(fn, x, sp.S.Reals)
            found[key] = list(got)[:8] if got.is_FiniteSet else []
        except Exception:
            found[key] = []
    zs, es = found["zeros"], found["extrema"]
    if zs:
        s.result.append(rf"\text{{{s.t['zeros']}: }} " + r",\; ".join(f"{tex(x)} = {tex(sp.simplify(z))}" for z in zs))
        s.say.append(f"{s.t['zeros']}: " + ", ".join(near(z) or str(z) for z in zs))
        marks += [(float(z), 0.0) for z in zs]
    for p in es:
        h, c = sp.simplify(f.subs(x, p)), sp.N(dd.subs(x, p))
        kind = "min" if c > 1e-12 else "max" if c < -1e-12 else "inflect"
        s.result.append(rf"\text{{{s.t[kind]}: }} \left({tex(sp.simplify(p))},\, {tex(h)}\right)")
        s.say.append(f"{s.t[kind]} ({near(p) or p}, {near(h) or h})")
        marks.append((float(p), float(h)))
    if not s.result:
        s.result, s.say = [rf"f'({tex(x)}) = {tex(d)}"], [s.t["graph"]]
    s.checked = all(zero(f.subs(x, z)) for z in zs) and all(zero(d.subs(x, p)) for p in es) if zs or es else None
    s.chart = chart(str(f), [("f", f)], x, *span([m[0] for m in marks], q["span"]), points=marks)
    return False


JOBS = {"solve": do_solve, "derivative": do_derivative, "integral": do_integral, "limit": do_limit, "ode": do_ode,
        "matrix": do_matrix, "simplify": do_simplify, "factor": do_simplify, "expand": do_simplify,
        "calculate": do_simplify, "function": do_study}


def work(q):
    q = {**{k: "" for k in ("expression", "variable", "from", "to", "point", "conditions", "order", "span", "action")}, **q}
    job = JOBS.get(q["action"])
    if job is None:
        return {"ok": False, "why": f"unknown action {q['action']!r}"}
    try:
        if q["span"]:
            a, b = (float(expr(v)) for v in q["span"])
            q["span"] = (a, b) if a < b else None
        s = Sheet("sr" if q.get("language") == "sr" else "en")
        numeric = job(q, s)
        return s.out(bool(numeric))
    except Bad as e:
        return {"ok": False, "why": str(e)}
    except Exception as e:
        return {"ok": False, "why": f"no exact solution found ({type(e).__name__})"}


if "REQUEST" in globals():
    print("@@" + json.dumps(work(json.loads(globals()["REQUEST"])), ensure_ascii=False))

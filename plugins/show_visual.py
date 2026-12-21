import json
import threading

PLUGIN = {
    "name": "show_visual",
    "description": (
        "Answer with a picture instead of words. This is the FIRST thing to use for almost every "
        "question: numbers, comparisons, how something works, what something looks like, shapes, "
        "functions, trends, physics. kind=chart draws a bar, line or scatter chart from data you "
        "provide in chart (JSON: {\"type\":\"line|bar|scatter\",\"title\":str,\"x_label\":str,"
        "\"y_label\":str,\"series\":[{\"name\":str,\"x\":[...],\"y\":[...]}]}). kind=function plots "
        "formulas of x, separated by semicolons, for example expressions='sin(x); x^2/10'. A formula "
        "of x and y draws its level curves (izohipse, contour lines) on a coloured map, for example "
        "expressions='x^2 + y^2'; to draw chosen levels write equations, for example "
        "'x^2 + y^2 = 1; x^2 + y^2 = 4'. For any maths concept (gradient, level curves, extrema, "
        "convergence) draw the real function with kind=function, never kind=image. "
        "kind=animation animates a formula of x and t, for example expression='sin(x - t)' for a "
        "travelling wave. kind=image finds a real picture of the query on the web and shows it; "
        "set where to browser to open an image search in the browser, or paint to open the picture "
        "in Paint. Say one short sentence about what is on screen; no long text unless asked. "
        "For data that keeps changing use live_plot instead. Not for a single plain fact (a capital city, "
        "a name, a date, how long something takes) and not for a short explanation of what a term or thing is "
        "(what RAM is, what an API is) unless the user asks to see it: answer those in words only."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "kind": {"type": "STRING", "description": "chart | function | animation | image"},
            "title": {"type": "STRING", "description": "Title shown on the picture"},
            "chart": {"type": "STRING", "description": "Chart JSON for kind=chart"},
            "expressions": {"type": "STRING", "description": "Formulas of x for kind=function, separated by ;"},
            "expression": {"type": "STRING", "description": "Formula of x and t for kind=animation"},
            "x_from": {"type": "NUMBER", "description": "Left end of the x range"},
            "x_to": {"type": "NUMBER", "description": "Right end of the x range"},
            "seconds": {"type": "NUMBER", "description": "Animation length, default 4"},
            "query": {"type": "STRING", "description": "What to find for kind=image, in English"},
            "where": {"type": "STRING", "description": "screen (default) | browser | paint"},
        },
        "required": ["kind"],
    },
}


def _log(player, text: str) -> None:
    if player:
        try:
            player.write_log(text)
        except Exception:
            pass


def _show(player, path, title: str) -> None:
    if player:
        player.show_image(str(path), title)


def _work(p: dict, player) -> None:
    from core import visual

    kind = str(p.get("kind") or "").lower()
    title = str(p.get("title") or "")
    try:
        if kind == "chart":
            from core.charts import render

            spec = p.get("chart")
            spec = json.loads(spec) if isinstance(spec, str) else spec
            _show(player, render(spec), str(spec.get("title") or title or "Chart"))
        elif kind == "function":
            _show(player, visual.plot_function(p.get("expressions") or "", p.get("x_from"), p.get("x_to"), title),
                  title or "Plot")
        elif kind == "animation":
            _show(player, visual.animate_function(p.get("expression") or "", p.get("x_from"), p.get("x_to"),
                                                  p.get("seconds") or 4.0, title), title or "Animation")
        elif kind == "image":
            query = str(p.get("query") or title).strip()
            where = str(p.get("where") or "screen").lower()
            if where.startswith("browser"):
                visual.open_image_search(query)
                return
            path, name = visual.find_image(query)
            if where.startswith("paint"):
                visual.open_in_paint(path)
            _show(player, path, title or name)
        else:
            _log(player, f"SYS: unknown visual kind {kind}")
    except Exception as e:
        _log(player, f"SYS: visual failed: {e}")


def _check(kind: str, p: dict) -> None:
    from core import visual

    if kind == "chart":
        spec = p.get("chart")
        spec = json.loads(spec) if isinstance(spec, str) else spec
        if not isinstance(spec, dict) or not spec.get("series"):
            raise ValueError("chart needs JSON with a series list")
    elif kind == "function":
        visual.check_function(str(p.get("expressions") or ""))
        visual._range(p.get("x_from"), p.get("x_to"))
    elif kind == "animation":
        from core import safe_expr

        safe_expr.compile_expr(str(p.get("expression") or ""), ("x", "t"))


def run(parameters: dict, player=None, session_memory=None) -> str:
    kind = str(parameters.get("kind") or "").lower()
    if kind not in ("chart", "function", "animation", "image"):
        return "kind must be chart, function, animation or image."
    if kind == "image" and not str(parameters.get("query") or parameters.get("title") or "").strip():
        return "I need to know what to find a picture of."
    try:
        _check(kind, parameters)
    except Exception as e:
        return (f"Nothing was drawn: {e}. Fix the input and call show_visual again; do not tell "
                "the user it is on screen.")
    threading.Thread(target=_work, args=(dict(parameters), player), daemon=True, name="visual").start()
    return ("Drawing it on the screen now. Say one short sentence about what the picture shows; "
            "do not read out data or explain at length unless the user asks.")

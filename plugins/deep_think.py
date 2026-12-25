"""Hand hard questions to the strong model on the user's Claude account.

The answer is worked out in the background so the live voice stays connected;
it is shown on screen and spoken as soon as it arrives.
"""
import threading

from core import lifecycle, profile

PLUGIN = {
    "name": "deep_think",
    "description": (
        "Ask the strong reasoning model on the user's Claude account. Use it for "
        "hard analytical, mathematical, physics or engineering questions, design "
        "and CAD advice, careful comparisons, planning and anything that needs "
        "real thinking or exact numbers. Pass the full question with every detail "
        "the user gave. It returns at once and works in the background: tell the "
        "user in a few words that you are working on it, then carry on. The "
        "answer is shown on screen and you will be asked to say it when it is "
        "ready. Set depth to deep only when the user asks for maximum care. Do "
        "not use it for small talk, time, weather or opening apps."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "question": {"type": "STRING", "description": "The full question, with all given numbers and context"},
            "language": {"type": "STRING", "description": "The language the user is speaking, e.g. English"},
            "depth": {"type": "STRING", "description": "normal (default, faster) or deep (slowest, most careful)"},
        },
        "required": ["question"],
    },
}

SESSION = "think"
SYSTEM = (
    "You are the reasoning core of a voice assistant. Work the problem carefully "
    "and accurately, and keep earlier questions in this session in mind. Reply in "
    "the language named on the first line of the request. Write formulas in plain readable text "
    "with Unicode symbols (∇f, x², √, ≤), never LaTeX. Start with one or two short spoken sentences that give "
    "the answer, then a line with three dashes, then the full working, formulas "
    "and numbers for the screen, in Markdown. Always include a graph when numbers, "
    "trends or comparisons are involved, and make the spoken part brief. Add it as a fenced block tagged chart holding JSON: "
    "{\"type\": \"line|bar|scatter\", \"title\": str, \"x_label\": str, "
    "\"y_label\": str, \"series\": [{\"name\": str, \"x\": [numbers or labels], "
    "\"y\": [numbers]}]} with real computed values, at most 400 points per series."
)

def _system() -> str:
    return "\n\n".join(x for x in (SYSTEM, profile.block()) if x)


def _llm():
    from memory.config_manager import get_provider_config
    from providers import registry

    return registry.build("claude_account", get_provider_config("claude_account"))


def _prewarm() -> None:
    try:
        _llm().prewarm(SESSION, _system())
    except Exception as e:
        print(f"[deep_think] warm-up skipped: {e}")


threading.Thread(target=_prewarm, daemon=True, name="deep-think-warm").start()


def _split(text: str) -> tuple[str, str]:
    spoken, _, detail = (text or "").partition("\n---")
    return spoken.strip(), detail.strip()


def _say(player, instruction: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(instruction)


def _work(question: str, language: str, depth: str, player) -> None:
    from core import session_rules as _sr

    lang = _sr.language() or "English"
    deep = depth.lower().startswith("deep")
    try:
        if deep:
            from core.models import TRACKER

            llm = _llm()
            with TRACKER.run("claude", str(getattr(llm, "model", "") or ""), "deep think"):
                text, _ = llm.complete(
                    [{"role": "system", "content": _system()},
                     {"role": "user", "content": f"Language: {lang}.\n\n{question}"}],
                    timeout=600, model=llm.model, effort="high", session=SESSION)
        else:
            from core.router import Router

            text = Router("think", rescue=True).think(_system(), f"Language: {lang}.\n\n{question}")
    except Exception as e:
        if player:
            player.write_log(f"SYS: deep_think failed: {e}")
        _say(player, f"The analysis could not be finished ({e}). Tell the user briefly in {lang}.")
        return
    from core.charts import extract, render

    body, charts = extract(text)
    spoken, detail = _split(body)
    if player:
        try:
            player.show_content("Analysis", detail or body)
        except Exception:
            pass
        for spec in charts[:1]:
            try:
                player.show_image(str(render(spec)), str(spec.get("title") or "Chart"))
            except Exception as e:
                player.write_log(f"SYS: chart failed: {e}")
    _say(player, (
        f"Your analysis of \"{question[:200]}\" is ready and is on the screen. "
        f"Say this answer to the user now, naturally, in {lang}, without adding to it: "
        f"{spoken or detail[:600]}"))


def run(parameters: dict, player=None, session_memory=None) -> str:
    question = str(parameters.get("question") or "").strip()
    language = str(parameters.get("language") or "").strip()
    depth = str(parameters.get("depth") or "normal").strip()
    if not question:
        return "I need the question first."
    if player:
        try:
            player.write_log(f"SYS: thinking about: {question[:120]}")
        except Exception:
            pass
    deep = depth.lower().startswith("deep")
    from core import usage

    if not deep and usage.banal(question):
        return ("This is a simple question. Answer it yourself now without deep_think, "
                "briefly, and do not call deep_think for it again.")

    def start() -> str:
        lifecycle.spawn("Analysis", _work, question, language, depth, player=player, name="deep-think")
        return ("Started. The answer is being worked out in the background and will be "
                "shown on screen and handed to you to say when it is ready. Tell the user "
                "in a few words that you are on it.")

    model = "opus" if deep else "sonnet"
    return usage.gate("think", model, usage.estimate("think", model), question, start)

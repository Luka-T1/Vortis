"""Hand hard questions to the strong model on the user's Claude account."""

PLUGIN = {
    "name": "deep_think",
    "description": (
        "Ask the strong reasoning model on the user's Claude account. Use it for "
        "hard analytical, mathematical, physics or engineering questions, design "
        "and CAD advice, careful comparisons, planning and anything that needs "
        "real thinking or exact numbers. Pass the full question with every detail "
        "the user gave. Speak back the short answer it returns; the full working "
        "is shown on screen. Do not use it for small talk, time, weather or "
        "opening apps."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "question": {"type": "STRING", "description": "The full question, with all given numbers and context"},
            "language": {"type": "STRING", "description": "The language the user is speaking, e.g. Serbian"},
        },
        "required": ["question"],
    },
}

SYSTEM = (
    "You are the reasoning core of a voice assistant. Work the problem carefully "
    "and accurately. Reply in the user's language. Start with one or two short "
    "spoken sentences that give the answer, then a line with three dashes, then "
    "the full working, formulas and numbers for the screen."
)


def run(parameters: dict, player=None, session_memory=None) -> str:
    question = str(parameters.get("question") or "").strip()
    language = str(parameters.get("language") or "").strip()
    if not question:
        return "I need the question first."
    try:
        from memory.config_manager import get_provider_config
        from providers import registry

        llm = registry.build("claude_account", get_provider_config("claude_account"))
        system = SYSTEM + (f" The user's language is {language}." if language else "")
        text, _ = llm.complete(
            [{"role": "system", "content": system},
             {"role": "user", "content": f"Think this through carefully.\n\n{question}"}],
            timeout=240)
    except Exception as e:
        return f"The reasoning model could not answer: {e}"
    spoken, _, detail = (text or "").partition("\n---")
    if player and detail.strip():
        try:
            player.show_content("Analysis", text.strip())
        except Exception:
            pass
    return spoken.strip() or text.strip() or "No answer came back."

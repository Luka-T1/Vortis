PLUGIN = {
    "name": "self_test",
    "description": (
        "Runs the assistant's own automatic tests when the user says 'testiraj prikaz', 'testiraj logiku', "
        "'testiraj gestove', 'testiraj glas', 'testiraj poruke', 'testiraj formulu', 'testiraj osnovno' or 'testiraj sve'. Pass the "
        "user's own words in text. Nothing is sent or opened; the result appears on the HUD."),
    "parameters": {
        "type": "OBJECT",
        "properties": {"text": {"type": "STRING", "description": "The user's own words"}},
        "required": ["text"],
    },
}


def _show(text: str) -> None:
    import html

    from gui import web_hud

    web_hud.show_doc("TESTOVI", tag="TEST", html=f"<p>{html.escape(text)}</p>")


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import selftests

    text = str(parameters.get("text") or "")
    if selftests.wants_basic(text):
        begin = getattr(getattr(player, "presence", None), "on_basic_test", None)
        return begin() if begin else "Osnovni test ide samo dok je Vortis pokrenut, ser."
    area = selftests.area_of_text(text)
    if not area:
        return "Reci šta da testiram: prikaz, logiku, gestove, glas, poruke, formulu, osnovno ili sve."
    return selftests.start(area, _show)

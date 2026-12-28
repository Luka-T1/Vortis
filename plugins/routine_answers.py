PLUGIN = {
    "name": "routine_answers",
    "description": (
        "Answer a question about the routines that Duet (the partner agent in the cloud) runs for "
        "the user, from the files Duet sent: 'šta je bilo u jutarnjem pregledu', 'koji hakatoni su "
        "aktuelni', 'kad mi je sledeći kolokvijum', 'ima li novih konkursa', 'šta ima u vestima', "
        "'šta je na agendi', 'koje rutine imam', 'ko ih radi'. Pass the user's question as it was "
        "said. Say the answer in one short sentence, with how old the data is, unless the user asked you to read it or asked for detail. When there is "
        "no data the answer says so and who should supply it: repeat that, never invent data. "
        "Duet owns the routines and their phone notifications; this tool only reads what Duet sent."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "question": {"type": "STRING", "description": "The user's question about a routine, as said"},
        },
        "required": ["question"],
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import duet_results

    question = str(parameters.get("question") or "").strip()
    if not question:
        return "Ask the user which routine they mean: morning overview, hackathons, exam, contests, news, agenda or the list of routines."
    try:
        found = duet_results.on_screen(question) or duet_results.answer(question)
    except Exception as exc:
        return f"The routine files could not be read now ({type(exc).__name__}). Tell the user that, and that Duet owns the routines."
    if found is None:
        return ("This is not a question about Duet's routines. Morning overview, hackathons, exams, contests, "
                "news, agenda and the list of routines are the ones I can answer.")
    return found

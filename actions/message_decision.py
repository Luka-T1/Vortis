from core import outbox, outcome


def message_decision(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    said = str(params.get("answer", "")).strip()
    if not said:
        return outcome.failed("send_message", "the user's answer was not given, "
                              "nothing was sent")
    if player and hasattr(player, "request_say"):
        outbox.bind(player.request_say)
    return outbox.answer(said)


TOOL = {
    "name": "message_decision",
    "description": (
        "Passes the user's spoken answer to the message draft that is waiting "
        "for confirmation. Call it with the user's EXACT words, after he has "
        "answered the question about the draft: 'pošalji' sends it, 'ne šalji' "
        "cancels it and 'izmeni ...' asks for a revision. Never call it with "
        "words the user did not say, and never to decide for him. Sending works "
        "only if the user's own voice said pošalji; your argument alone never "
        "sends, the CONFIRM button on the screen does."
    ),
    "tier": "core",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "answer": {
                "type": "STRING",
                "description": "The user's exact words answering the confirmation question"
            }
        },
        "required": ["answer"]
    },
    "handler": message_decision,
}

from actions import browser_dm
from core import outcome


def prepare_post(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params = parameters or {}
    platform = str(params.get("platform", "")).strip()
    text = str(params.get("post_text", "")).strip()
    if not platform:
        return outcome.failed("prepare_post", "no platform was given")
    result = browser_dm.prepare_post(platform, text)
    try:
        from core import duet_context

        note = duet_context.brand_note()
    except Exception:
        note = ""
    return f"{result}\n{note}" if note else result


TOOL = {
    "name": "prepare_post",
    "description": (
        "Prepares a LinkedIn or Instagram post: opens the compose page with the "
        "text ready. It NEVER posts; the user presses Post himself. Write "
        "'post_text' in his own humanized style. Tell the user the page is open "
        "and that the final click is his."
    ),
    "tier": "extra",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "platform": {"type": "STRING", "description": "LinkedIn or Instagram"},
            "post_text": {"type": "STRING", "description": "The post text"}
        },
        "required": ["platform", "post_text"]
    },
    "handler": prepare_post,
}

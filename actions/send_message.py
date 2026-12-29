from actions import browser_dm
from core import outbox, outcome


def _send_whatsapp(receiver: str, message: str, subject: str = "") -> str:
    """Only the user's own chat. Checked here again, right before anything is
    opened, because this is the last step before WhatsApp."""
    from core import send_guard, whatsapp_self

    reason = send_guard.recipient_reason("whatsapp", receiver)
    if reason:
        return outcome.failed("send_message", reason, platform="WhatsApp", to=receiver)
    return whatsapp_self.deliver(message)


def _blocked_sender(name: str):
    """Telegram, Signal, Discord and Messenger have no way to check whose chat is
    open. The code that typed into them blind is gone; this only says so."""
    def send(receiver: str, message: str, subject: str = "") -> str:
        from core import send_guard

        return outcome.failed("send_message", send_guard.blind_platform_reason(name), platform=name, to=receiver)
    return send


def _register() -> None:
    outbox.register("whatsapp", _send_whatsapp)
    for name in ("telegram", "signal", "discord", "messenger"):
        outbox.register(name, _blocked_sender(name))
    outbox.register("instagram", browser_dm.send_instagram)
    outbox.register("linkedin", browser_dm.send_linkedin)
    outbox.register("email", browser_dm.send_email)


_register()


def send_message(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
) -> str:
    params       = parameters or {}
    receiver     = str(params.get("receiver", "")).strip()
    message_text = str(params.get("message_text", "")).strip()
    platform     = str(params.get("platform", "whatsapp")).strip()
    subject      = str(params.get("subject", "")).strip()

    if not receiver:
        return outcome.failed("send_message", "no recipient was given")
    if not message_text:
        return outcome.failed("send_message", "no message text was given",
                              to=receiver)

    if player:
        player.write_log(f"[msg] draft for {receiver} on {platform}")
        if hasattr(player, "request_say"):
            outbox.bind(player.request_say)
    return outbox.propose(platform, receiver, message_text, subject)


# ── Tool declaration (auto-discovered by core/action_loader.py) ──────────────
TOOL = {
    "name": "send_message",
    "description": (
        "Prepares a message for ONE recipient. WhatsApp works ONLY for the "
        "user's own chat with himself: receiver 'me'. E-mail with receiver "
        "'me' goes to his own mailbox. Any other WhatsApp contact is refused: "
        "then show him the text with show_text so he can copy it. It NEVER sends by "
        "itself: it writes the draft and puts a confirmation card with the "
        "recipient, the app and the text on the screen. Write 'message_text' "
        "in the USER'S OWN LANGUAGE and in his own humanized style, exactly "
        "what he asked to be said; for e-mail give 'subject' too. After the "
        "call, ask the user the short question from the result out loud, then "
        "pass his exact words to message_decision. Calling this tool again "
        "for the same recipient replaces the draft, which is how an edit is "
        "done. Never tell the user a message was sent unless a later result "
        "said status=done."
    ),
    "tier": "core",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "receiver": {
                "type": "STRING",
                "description": "Recipient; 'me' for the user himself"
            },
            "message_text": {
                "type": "STRING",
                "description": "The message to send"
            },
            "platform": {
                "type": "STRING",
                "description": "Platform: WhatsApp, Instagram, LinkedIn, Telegram, e-mail, etc."
            },
            "subject": {
                "type": "STRING",
                "description": "E-mail subject, only for e-mail"
            }
        },
        "required": [
            "receiver",
            "message_text",
            "platform"
        ]
    },
    "handler": send_message,
}

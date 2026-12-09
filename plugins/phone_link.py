import sys
import threading

PLUGIN = {
    "name": "phone_link",
    "description": (
        "Reach the assistant from the user's phone through their own Telegram bot, served by this PC "
        "(no server needed while the PC is on). Actions: 'setup' saves the bot token the user got from "
        "BotFather; 'pair' makes a six-digit code the user sends to the bot from their phone; 'start' "
        "and 'stop' the link; 'status'; 'send' pushes a text to the phone, for 'send this to my phone'. "
        "Tasks sent from the phone are done by the Operator and answered there."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "setup, pair, start, stop, status or send"},
            "token": {"type": "STRING", "description": "Bot token, for setup"},
            "text": {"type": "STRING", "description": "Text to send, for send"},
        },
        "required": ["action"],
    },
}

_state = {"link": None, "player": None}


def _log(text: str) -> None:
    player = _state["player"]
    if player:
        try:
            player.write_log(text)
            return
        except Exception:
            pass
    print(text)


def _handle(text: str) -> str:
    from core import phone_link
    from core.operate import agent

    fast = phone_link.quick(text)
    if fast is not None:
        return fast
    _log(f"SYS: phone task: {text[:120]}")
    result = agent.run(text, "English", False, _log)
    spoken, _, detail = result.partition("\n---")
    return (spoken.strip() + ("\n\n" + detail.strip() if detail.strip() else "")).strip()


def _link():
    from core import phone_link

    if _state["link"] is None:
        _state["link"] = phone_link.PhoneLink(_handle, _log)
    return _state["link"]


def _autostart() -> None:
    from core import phone_link

    cfg = phone_link.read_config()
    if cfg.get("TELEGRAM_BOT_TOKEN") and phone_link.chat_ids(cfg):
        _link().start()


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import phone_link

    if player is not None:
        _state["player"] = player
    action = str(parameters.get("action") or "status").strip().lower()
    link = _link()
    try:
        if action == "setup":
            token = str(parameters.get("token") or "").strip()
            if ":" not in token:
                return "That does not look like a bot token. It comes from BotFather and contains a colon."
            link.cfg["TELEGRAM_BOT_TOKEN"] = token
            phone_link.write_config(link.cfg)
            me = link.call("getMe")
            link.start()
            return f"Saved. The bot is @{me.get('username')}. Next, pair the phone."
        if action == "pair":
            if not link.token:
                return "Set up the bot token first."
            link.start()
            code = link.new_pair_code()
            if player:
                try:
                    player.show_content("Phone pairing", f"Send this code to your bot on Telegram:\n\n# {code}")
                except Exception:
                    pass
            return f"Tell the user to send the code {' '.join(code)} to their bot from the phone. It is on the screen too."
        if action == "start":
            return f"Phone link {link.start()}."
        if action == "stop":
            link.stop()
            return "Phone link stopped."
        if action == "send":
            text = str(parameters.get("text") or "").strip()
            if not text:
                return "What should I send?"
            n = link.send(text)
            return "Sent to the phone." if n else "No phone is paired yet."
        if action == "status":
            paired = len(phone_link.chat_ids(link.cfg))
            return (f"Phone link is {'on' if link.running else 'off'}, bot token "
                    f"{'set' if link.token else 'missing'}, {paired} phone(s) paired.")
    except Exception as e:
        return f"Phone link failed: {e}"
    return "Unknown action. Use setup, pair, start, stop, status or send."


if "pytest" not in sys.modules:
    _timer = threading.Timer(8.0, _autostart)
    _timer.daemon = True
    _timer.start()

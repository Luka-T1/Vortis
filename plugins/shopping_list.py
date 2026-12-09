import threading
import time

PLUGIN = {
    "name": "shopping_list",
    "description": (
        "The user's shopping list. Actions: 'add' items, 'remove' items, 'list' what is on it, "
        "'clear' it, 'spent' this month's spending from scanned receipts, and 'scan' a receipt or "
        "bill the user holds up to the PC webcam: bought items are ticked off, the total is logged "
        "and a bill with a due date gets a reminder the day before. Scan works in the background: "
        "tell the user to hold the paper still in front of the camera. Use for 'add milk to the "
        "list', 'what do I need to buy', 'scan this receipt'."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "add, remove, list, clear, spent or scan"},
            "items": {"type": "STRING", "description": "Item names separated by commas"},
            "quantity": {"type": "STRING", "description": "Optional amount, e.g. 2 l"},
        },
        "required": ["action"],
    },
}

_busy = {"scan": False}


def _say(player, text: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(text)


def _remind(due, payee: str, total, currency: str) -> str:
    from core.routines import desktop

    eng = desktop.engine()
    if eng is None:
        return ""
    at = due.replace(hour=9, minute=0).timestamp() - 86400
    if at <= time.time():
        at = time.time() + 600
    text = f"The {payee or 'bill'} of {total} {currency} is due on {due:%d %B}."
    eng.add(f"Pay {payee or 'bill'}", "say", text,
            {"type": "time", "rule": {"type": "once", "at_ts": at}}, source="receipt")
    return f" A reminder is set for {time.strftime('%d %B %H:%M', time.localtime(at))}."


def _scan(player) -> None:
    from core import llm_cli, shopping, webcam

    try:
        time.sleep(2.5)
        img = webcam.snapshot(shopping.RECEIPTS / f"{time.strftime('%Y%m%d-%H%M%S')}.jpg")
        data = llm_cli.ask_json(shopping.RECEIPT_PROMPT.format(image=img.name), allowed=("Read",),
                                cwd=img.parent, timeout=180)
        if not isinstance(data, dict) or data.get("readable") is False:
            _say(player, "The receipt was too blurry to read. Ask the user to hold it closer and still, then scan again.")
            return
        bought = shopping.remove([str(x) for x in data.get("items") or []])
        total, currency, shop = data.get("total"), str(data.get("currency") or ""), str(data.get("shop") or "")
        msg = f"Scanned a {data.get('kind') or 'receipt'} from {shop or 'an unknown shop'}"
        if isinstance(total, (int, float)):
            shopping.record_spend(total, currency, shop)
            msg += f", total {total} {currency}"
        msg += "."
        if bought:
            msg += f" Ticked off: {', '.join(bought)}."
        due = shopping.parse_due(data.get("due"))
        if data.get("kind") == "bill" and due:
            msg += _remind(due, shop, total, currency)
        _say(player, f"Tell the user briefly: {msg}")
    except Exception as e:
        _say(player, f"The scan failed ({e}). Tell the user briefly.")
    finally:
        _busy["scan"] = False


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import shopping

    action = str(parameters.get("action") or "").strip().lower()
    names = shopping.split_items(str(parameters.get("items") or ""))
    try:
        if action == "add":
            if not names:
                return "Which items?"
            added = shopping.add(names, str(parameters.get("quantity") or ""))
            return f"Added {', '.join(added)}." if added else "Those are already on the list."
        if action == "remove":
            gone = shopping.remove(names)
            return f"Removed {', '.join(gone)}." if gone else "None of those were on the list."
        if action == "list":
            return shopping.spoken_list()
        if action == "clear":
            return f"Cleared {shopping.clear()} item(s)."
        if action == "spent":
            sums = shopping.month_spend()
            if not sums:
                return "No receipts scanned this month."
            return "This month: " + ", ".join(f"{v} {k}".strip() for k, v in sums.items()) + "."
        if action == "scan":
            if _busy["scan"]:
                return "A scan is already running."
            _busy["scan"] = True
            threading.Thread(target=_scan, args=(player,), daemon=True, name="receipt").start()
            return "Scanning in a few seconds. Tell the user to hold the receipt still in front of the webcam."
    except Exception as e:
        return f"Shopping list failed: {e}"
    return "Unknown action. Use add, remove, list, clear, spent or scan."

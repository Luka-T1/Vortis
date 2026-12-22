from core import lifecycle

PLUGIN = {
    "name": "summarize_quiz",
    "description": (
        "Summarise a YouTube video or a web page and quiz the user on it. Action 'summarize' takes "
        "a url; without one it uses the link the user copied, else the address open in the front browser window. It works in the background: tell the "
        "user in a few words that you are on it; the summary and quiz appear on screen and you will "
        "be asked to say the essence. Key facts become study cards. Action 'question' gives the next "
        "quiz question to read aloud; action 'answer' checks the user's choice (A, B, C or D); "
        "action 'score' gives the result. Use for 'summarise this video', 'what is this page about', "
        "'quiz me on it'."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "summarize, question, answer or score"},
            "url": {"type": "STRING", "description": "Video or page address, if the user gave one"},
            "choice": {"type": "STRING", "description": "The user's option letter, for answer"},
            "cards": {"type": "BOOLEAN", "description": "Save key facts as study cards (default true)"},
        },
        "required": ["action"],
    },
}

_quiz = {"items": [], "pos": 0, "right": 0, "title": "", "busy": False}


def _screen_url() -> str:
    """The address open in the front browser window (core/openpages), only while typing in other
    apps is allowed: it is copied with the browser's own Ctrl+L, Ctrl+C."""
    from core import send_guard

    if send_guard.hands_reason() or send_guard.under_test():
        return ""
    try:
        from core import openpages

        found = openpages.open_addresses(may_copy=True)
        return found[0] if found else ""
    except Exception:
        return ""


def _say(player, text: str) -> None:
    say = getattr(player, "request_say", None) if player else None
    if callable(say):
        say(text)


def _log(player, text: str) -> None:
    if player:
        try:
            player.write_log(text)
        except Exception:
            pass


def _work(url: str, cards: bool, player) -> None:
    from core import digest, srs

    try:
        data = digest.digest(url)
    except Exception as e:
        _log(player, f"SYS: summary failed: {e}")
        _say(player, f"The summary could not be made ({e}). Tell the user briefly.")
        return
    finally:
        _quiz["busy"] = False
    _quiz.update(items=data["quiz"], pos=0, right=0, title=data["title"])
    saved = 0
    if cards:
        deck = data["title"][:40] or "summaries"
        for c in data["cards"]:
            try:
                srs.add(c["front"], c["back"], deck)
                saved += 1
            except Exception:
                pass
    body = f"# {data['title']}\n\n{data['summary']}"
    if data["quiz"]:
        body += "\n\n## Quiz\n\n" + digest.quiz_markdown(data["quiz"])
    if player:
        try:
            player.show_content("Summary", body)
        except Exception:
            pass
    extra = f" {saved} study card(s) were saved." if saved else ""
    quiz = f" A {len(data['quiz'])}-question quiz is ready; offer it." if data["quiz"] else ""
    _say(player, f"The summary of \"{data['title']}\" is on the screen. Say this to the user now: "
                 f"{data['spoken']}{extra}{quiz}")


def _question() -> str:
    items, pos = _quiz["items"], _quiz["pos"]
    if not items:
        return "There is no quiz yet. Summarise a video or page first."
    if pos >= len(items):
        return _score()
    q = items[pos]
    opts = "; ".join(f"{'ABCD'[i]}) {o}" for i, o in enumerate(q["options"]))
    return f"Question {pos + 1} of {len(items)}. Read it aloud and wait: {q['q']} Options: {opts}"


def _answer(choice: str) -> str:
    items, pos = _quiz["items"], _quiz["pos"]
    if not items or pos >= len(items):
        return "No question is open."
    letter = (choice or "").strip().upper()[:1]
    if letter not in "ABCD" or not letter:
        return "I need the option letter: A, B, C or D."
    q = items[pos]
    _quiz["pos"] += 1
    right = "ABCD".index(letter) == q["answer"]
    _quiz["right"] += int(right)
    verdict = "Correct." if right else f"Not quite, it is {'ABCD'[q['answer']]}) {q['options'][q['answer']]}."
    more = " Ask whether to continue." if _quiz["pos"] < len(items) else " That was the last one; give the score."
    return f"{verdict} {q['why']}{more}"


def _score() -> str:
    done = _quiz["pos"]
    if not done:
        return "No answers yet."
    return f"Score: {_quiz['right']} of {done} on \"{_quiz['title']}\"."


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import digest

    action = str(parameters.get("action") or "").strip().lower()
    if action == "summarize":
        url = digest.find_url(str(parameters.get("url") or "")) or digest.clipboard_url() or _screen_url()
        if not url:
            return ("I need the link. Ask the user to copy the address of the video or page, then try again "
                    "(reading it from the open browser is off while typing in other apps is switched off).")
        if _quiz["busy"]:
            return "A summary is already being made."
        _quiz["busy"] = True
        cards = parameters.get("cards")
        _log(player, f"SYS: summarising {url}")
        lifecycle.spawn("Summary", _work, url, True if cards is None else bool(cards), player=player, name="summary")
        return "Started. Tell the user in a few words that you are reading it."
    if action == "question":
        return _question()
    if action == "answer":
        return _answer(str(parameters.get("choice") or ""))
    if action == "score":
        return _score()
    return "Unknown action. Use summarize, question, answer or score."

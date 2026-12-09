PLUGIN = {
    "name": "read_aloud",
    "description": (
        "Reads a prepared document aloud with the ElevenLabs voice while the text is shown on the "
        "screen with the current paragraph highlighted. action=start with source: a file path "
        "(pdf, docx, pptx, md, txt, html), 'screen' for what is on the screen now, 'last' for the "
        "newest saved result or brief, 'brief' for the morning brief, or words from the title of a "
        "saved report. action=pause, resume, next, back, goto (paragraph number), status, stop. "
        "Closing the reading card on the screen also stops it. Use this whenever the user says read "
        "it, read it to me, procitaj, or listen to the document."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "start | pause | resume | next | back | goto | status | stop"},
            "source": {"type": "STRING", "description": "For start: path, screen, last, brief, or title words"},
            "from_paragraph": {"type": "INTEGER", "description": "For start or goto: paragraph number, default 1"},
        },
        "required": ["action"],
    },
}


def _screen_text() -> tuple[str, str]:
    from core import read_aloud
    from gui import web_hud

    doc = web_hud.STATE.get("doc") or web_hud._LAST.get("doc") or {}
    text = doc.get("text") or read_aloud.strip_html(doc.get("html") or "")
    return str(doc.get("title") or "Screen"), text


def _source(src: str) -> tuple[str, str]:
    from pathlib import Path

    from core import read_aloud, reports

    s = (src or "").strip().strip('"')
    # "ekran" and "ovo" are accepted spoken Serbian aliases for "screen" and "this".
    if not s or s.lower() in ("screen", "this", "ekran", "ovo"):
        return _screen_text()
    p = Path(s).expanduser()
    if p.suffix and p.is_file():
        return p.stem, read_aloud.text_of(p)
    found = reports.find(s)
    if not found:
        raise FileNotFoundError(f"nothing found for '{s}'")
    return found["title"] or found["name"], reports.read(found["path"], 400_000)


def _guard(player):
    host = getattr(getattr(player, "request_say", None), "__self__", None)
    fn = getattr(host, "set_speaking", None)

    def guard(on: bool) -> None:
        if callable(fn):
            try:
                fn(on)
            except Exception:
                pass

    return guard


def _display(title: str):
    from gui import web_hud

    box = {"id": 0, "closed": False}

    def show(reader) -> None:
        doc = web_hud.STATE.get("doc")
        if box["id"] and not doc:
            box["closed"] = True
            reader.stop()
            return
        if box["id"] and doc and doc.get("id") != box["id"]:
            return
        web_hud.show_doc(f"READING · {title}", tag="VOICE", html=reader.render(), keep=bool(box["id"]))
        box["id"] = web_hud._SEQ[0]

    return show, box


def _start(parameters: dict, player) -> str:
    from core import confirm, read_aloud

    try:
        title, text = _source(str(parameters.get("source") or ""))
    except Exception as e:
        return f"I could not open it: {e}."
    try:
        speaker = read_aloud.ElevenSpeaker()
    except Exception as e:
        return f"ElevenLabs is not ready: {e}."
    show, _ = _display(title)

    def ended(reason: str) -> None:
        if reason.startswith("error"):
            from core import specialists

            specialists.say(player, f"Reading stopped because of an {reason}. Tell the user briefly.")

    try:
        reader = read_aloud.Reader(title, text, speaker, show=show, on_end=ended, guard=_guard(player))
    except ValueError as e:
        return str(e)
    first = int(parameters.get("from_paragraph") or 1)
    if first > 1:
        reader.goto(first - 1)
        reader.index = reader.jump or 0

    def go() -> str:
        read_aloud.begin(reader)
        return f"reading {title}"

    if reader.chars > read_aloud.CONFIRM_ABOVE:
        if confirm.pending_title():
            return "Another confirmation is already on screen; finish that one first."
        return confirm.request("read-aloud", f"READ ALOUD: {title[:60]}",
                               f"{len(reader.pars)} paragraphs, about {reader.chars:,} characters of "
                               f"ElevenLabs credit.", go)
    go()
    return (f"Reading '{title}' now, {len(reader.pars)} paragraphs. Do not speak over it; "
            f"say nothing more.")


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import read_aloud

    action = str(parameters.get("action") or "").strip().lower()
    if action == "start":
        return _start(parameters, player)
    r = read_aloud.current()
    if not r:
        return "Nothing is being read right now."
    if action == "stop":
        r.stop()
        return "Stopped reading."
    if action == "pause":
        r.pause()
        return "Paused."
    if action == "resume":
        r.resume()
        return "Continuing."
    if action in ("next", "back"):
        n = r.skip(1 if action == "next" else -1)
        return f"Paragraph {n + 1}."
    if action == "goto":
        n = r.goto(int(parameters.get("from_paragraph") or 1) - 1)
        return f"Paragraph {n + 1}."
    if action == "status":
        return (f"Reading '{r.title}', paragraph {r.index + 1} of {len(r.pars)}"
                f"{', paused' if r.paused else ''}.")
    return "action must be start, pause, resume, next, back, goto, status or stop."

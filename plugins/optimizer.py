import threading

PLUGIN = {
    "name": "optimizer",
    "description": (
        "The background optimizer that watches the PC and Vortis for things that are not optimal "
        "(a program stuck on the CPU, memory almost full, a full disk, old temp files and installers, "
        "too many startup apps, a long uptime, a low battery, high Claude usage) and suggests fixes. "
        "action=status lists what it found; action=scan checks right now; action=report writes an "
        "optimization document in any format (pdf, docx, html, md, txt, json, xlsx), saves it on the "
        "PC in Documents\\Vortis and opens it; action=show puts the findings on the screen; "
        "action=dismiss hides one finding (number from status) for some days; action=on or off "
        "switches the watcher; action=quiet or talk turns its spoken suggestions off or on."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "status | scan | report | show | dismiss | on | off | quiet | talk"},
            "format": {"type": "STRING", "description": "For report: pdf (default), docx, html, md, txt, json, xlsx"},
            "open": {"type": "BOOLEAN", "description": "For report: open the file when done, default true"},
            "folder": {"type": "STRING", "description": "For report: where to save, default Documents\\Vortis"},
            "number": {"type": "INTEGER", "description": "For dismiss: the finding number"},
            "days": {"type": "NUMBER", "description": "For dismiss: how many days, default 7"},
            "deep": {"type": "BOOLEAN", "description": "For report: add a written analysis by the model"},
        },
        "required": ["action"],
    },
}


def _listing(items) -> str:
    if not items:
        return "Nothing needs attention right now."
    return " ".join(f"{i}. {f.title}." for i, f in enumerate(items, 1))


def _analysis(opt) -> str:
    from core import gemini

    facts = "\n".join(f"- {f.line()} Fixes: {'; '.join(f.fix)}" for f in opt.active())
    if not facts:
        return ""
    text = gemini.text(
        "You are a Windows performance engineer. In at most 180 words, explain which of these findings "
        "matters most for a laptop with an i5-8250U, 24 GB RAM and no GPU that also runs a voice "
        "assistant and Autodesk Inventor, and give the order to fix them. Plain markdown, no headings.\n"
        + facts, tier=gemini.SMART, timeout_ms=45_000)
    return (text or "").strip()


def _report(opt, fmt: str, open_it: bool, folder: str, deep: bool, player) -> None:
    from core import export, reports, specialists

    try:
        opt.scan(True)
        md = opt.report_md(_analysis(opt) if deep else "")
        path = export.export("Optimization report", md, fmt, folder or None, data=[f.__dict__ for f in opt.active()])
        reports.remember("Optimization report", md)
        opened = export.open_file(path) if open_it else False
    except Exception as e:
        specialists.say(player, f"The optimization report failed: {e}. Tell the user briefly.")
        return
    if player:
        try:
            player.write_log(f"SYS: optimization report saved to {path}")
        except Exception:
            pass
    specialists.say(player, f"The optimization report is saved as {path.name} in {path.parent}"
                            f"{' and opened' if opened else ''}. Tell the user in one sentence.")


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import export, optimizer

    opt = optimizer.get()
    action = str(parameters.get("action") or "status").strip().lower()
    if action == "status":
        items = opt.active()
        state = "" if opt.enabled else " The watcher is switched off."
        return _listing(items) + state
    if action == "scan":
        try:
            items = opt.scan(True)
        except Exception as e:
            return f"The scan failed: {e}"
        return _listing(items)
    if action == "show":
        from core import reports

        md = opt.report_md()
        if player:
            try:
                player.show_content("Optimizer", md)
            except Exception:
                pass
        return reports.spoken(md, 300) or "The findings are on the screen."
    if action == "report":
        try:
            fmt = export.fmt_of(parameters.get("format") or "pdf")
        except ValueError as e:
            return str(e)
        threading.Thread(target=_report, args=(opt, fmt, parameters.get("open") is not False,
                                               str(parameters.get("folder") or ""), bool(parameters.get("deep")),
                                               player), daemon=True, name="optimizer-report").start()
        return f"Writing the optimization report as {fmt.upper()}; I will say when it is saved. Tell the user briefly."
    if action == "dismiss":
        items = opt.active()
        try:
            f = items[int(parameters.get("number") or 0) - 1]
        except (ValueError, IndexError):
            return "Which number? " + _listing(items)
        days = float(parameters.get("days") or 7)
        opt.dismiss(f.id, days)
        return f"I will not mention '{f.title}' for {days:g} days."
    if action in ("on", "off"):
        opt.enabled = action == "on"
        opt.save()
        if opt.enabled:
            opt.start()
        return f"The optimizer is {'watching' if opt.enabled else 'switched off'}."
    if action in ("quiet", "talk"):
        opt.voice = action == "talk"
        opt.save()
        return "I will suggest optimizations by voice." if opt.voice else "I will keep optimization tips to myself until asked."
    return "action must be status, scan, report, show, dismiss, on, off, quiet or talk."

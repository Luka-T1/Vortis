PLUGIN = {
    "name": "capabilities",
    "description": (
        "Answer 'what can you do', 'help' or 'how do I start': shows what the assistant can do and "
        "a first-steps checklist on the screen, ticked from what has already worked on this PC, "
        "and suggests the next step to try."),
    "parameters": {"type": "OBJECT", "properties": {}, "required": []},
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    try:
        from core import first_steps

        done = first_steps.evidence()
        if player:
            try:
                player.show_content("Vortis", first_steps.checklist_markdown(done))
            except Exception:
                pass
        count, total = sum(done.values()), len(done)
        nxt = first_steps.next_step(done)
        tail = (f" Suggest trying next: {nxt[0]}, for example {nxt[1]}" if nxt
                else " Every first step is done.")
        groups = ", ".join(name.lower() for name, _ in first_steps.CAPABILITIES)
        return (f"The list is on the screen. Capabilities: {groups}. First steps done: "
                f"{count} of {total}.{tail} Keep it to two or three sentences.")
    except Exception as e:
        return f"The overview could not be built: {e}"

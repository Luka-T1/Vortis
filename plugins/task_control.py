from core import lifecycle

PLUGIN = {
    "name": "task_control",
    "description": (
        "The user's tasks as separate jobs, each with its own id and state. action=list names the "
        "recent tasks and where each one stands; status tells how one is going; cancel stops one "
        "('cancel that', 'stop the brief', 'cancel everything' -> task='all') so its result never "
        "reaches the user; show brings a finished task's result back onto the screen ('show the "
        "brief again'). task is a task id, a word from its title, 'current' (default) or 'all'."),
    "brief": "The user's tasks: list, status, cancel, show a result again.",
    "tier": "core",
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "list (default) | status | cancel | show"},
            "task": {"type": "STRING", "description": "Task id, a title word, current or all"},
        },
    },
}


def _pick(reg, key: str, open_only: bool = False):
    key = str(key or "current").strip().lower()
    jobs = reg.jobs(100, include_inline=False)
    if open_only:
        jobs = [j for j in jobs if j.status in lifecycle.OPEN]
    if key in ("", "current", "latest", "last", "that", "it"):
        return jobs[:1]
    if key == "all":
        return jobs
    exact = [j for j in jobs if j.id.lower() == key]
    return exact or [j for j in jobs if key in j.title.lower() or key in j.request.lower()][:1]


def _cancel(job) -> bool:
    if job.origin == "engine":
        from core.tasks import desktop
        eng = desktop.engine()
        if eng is not None and eng.cancel(job.id):
            return lifecycle.registry().cancel(job, "cancelled by the user") or job.cancelled
    return lifecycle.registry().cancel(job, "cancelled by the user")


def run(parameters: dict, player=None, session_memory=None) -> str:
    reg = lifecycle.registry()
    action = str(parameters.get("action") or "list").strip().lower()
    key = parameters.get("task") or ""

    if action == "list":
        jobs = reg.jobs(10, include_inline=False)
        if not jobs:
            return "There are no tasks yet."
        return "\n".join(lifecycle.describe(j) for j in jobs)

    if action == "cancel":
        targets = _pick(reg, key, open_only=True)
        if not targets:
            return "Nothing is running that could be cancelled."
        stopped = [j for j in targets if _cancel(j)]
        if not stopped:
            return "That task has already finished, so there was nothing to cancel."
        return "Cancelled: " + ", ".join(f"{j.title} ({j.id})" for j in stopped)

    targets = _pick(reg, key)
    if not targets:
        return "I could not find that task."
    job = targets[0]

    if action == "status":
        line = lifecycle.describe(job)
        if job.status in lifecycle.OPEN and job.progress:
            line += f"\nLatest step: {job.progress[-1]}"
        if job.error:
            line += f"\nError: {job.error[:300]}"
        if job.question:
            line += f"\nWaiting for the user: {job.question[:300]}"
        return line

    if action == "show":
        if job.status in lifecycle.OPEN:
            return f"'{job.title}' is still running; its result will be shown when it is ready."
        reg.claim_screen(job)
        if lifecycle.replay(job, player):
            return f"'{job.title}' is back on the screen. Say one short sentence."
        if job.result and player is not None and callable(getattr(player, "show_content", None)):
            player.show_content(job.title, job.result[:4000])
            return f"'{job.title}' is back on the screen. Say one short sentence."
        return f"'{job.title}' left nothing to show."

    return f"Unknown action '{action}'. Use list, status, cancel or show."

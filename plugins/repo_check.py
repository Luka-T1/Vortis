PLUGIN = {
    "name": "repo_check",
    "description": (
        "Looks for errors in the user's OWN GitHub repos and prepares a fix. action=scan ('proveri moje repoe', "
        "'ima li grešaka na mojim repozitorijumima') reads the CI results and the code, read only. action=fix with "
        "repo ('predloži popravku za Neural') prepares and tests a fix on a separate local branch and shows the diff. "
        "It never pushes or opens a pull request: only the user's click on the card does. Notifications and reviews "
        "are github_inbox, not this."),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "scan (default) or fix"},
            "repo": {"type": "STRING", "description": "Repository name, for fix"},
        },
    },
}


def run(parameters: dict, player=None, session_memory=None) -> str:
    from core import repo_check, specialists

    params = parameters or {}
    action = str(params.get("action") or "scan").strip().lower()
    repo = str(params.get("repo") or "").strip()
    if action in ("push", "publish", "pr", "merge", "send"):
        return "Slanje na GitHub pokreće samo korisnikov klik na kartici, ne glas."
    if action not in ("scan", "fix"):
        return "Nepoznata radnja. Dozvoljeno: scan, fix."
    if action == "fix" and not repo:
        return "Za koji repozitorijum da pripremim popravku?"

    def announce(text: str) -> None:
        from core import session_rules

        specialists.say(player, f"Tell the user exactly this, {session_rules.spoken()}: {text}")

    if not repo_check.start(action, repo, announce):
        return "Provera repozitorijuma je već u toku, javiću kad bude gotova."
    return "Pokrenuo sam, javiću rezultat čim bude gotov. Ne tvrdi ništa o rezultatu dok ne stigne."

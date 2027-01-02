"""Does the model pick the right tool? Real requests, the app's real prompt and tool list.

Every request gets its own fresh session, the first tool the model asks for is written down, and
the session is closed. Nothing is ever executed, so a request to delete a file or to lock the PC is
safe to measure. `run` in scripts/eval_tools.py does the asking; this file holds the requests and
the scoring, so both can be tested without a model.

`want` lists every tool that is a right answer. NONE means that the right answer is words alone.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path

NONE = ""
SHUT = ("shutdown", "shutdown_jarvis")
LOOKUP = ("web_search", "show_visual")
# Called on the side, next to the tool that does the job.
SILENT = {"save_memory", "learn_preferences"}


@dataclass(frozen=True)
class Case:
    lang: str
    text: str
    want: tuple[str, ...]


def _c(lang: str, text: str, *want: str) -> Case:
    return Case(lang, text, want)


CASES: tuple[Case, ...] = (
    # ── Serbian, the everyday ones ────────────────────────────────────────
    _c("sr", "Otvori Spotify.", "open_app"),
    _c("sr", "Pojačaj zvuk na sedamdeset posto.", "computer_settings"),
    _c("sr", "Pusti sledeću pesmu.", "computer_settings"),
    _c("sr", "Smanji osvetljenje ekrana.", "computer_settings"),
    _c("sr", "Kakvo je vreme sutra u Novom Sadu?", "weather_report"),
    _c("sr", "Hoće li padati kiša za vikend u Beogradu?", "weather_report"),
    _c("sr", "Šta vidiš na mom ekranu?", "screen_process"),
    _c("sr", "Šta držim u ruci?", "screen_process"),
    _c("sr", "Zatvori kameru.", "close_camera", "hud_panels"),
    _c("sr", "Koliko mi je zauzet procesor?", "system_status"),
    _c("sr", "Pusti Bohemian Rhapsody na YouTube-u.", "youtube_video"),
    _c("sr", "Otvori sajt fon.bg.ac.rs.", "browser_control"),
    _c("sr", "Ko je juče pobedio u Evroligi?", *LOOKUP),
    _c("sr", "Prebaci Chrome na levu polovinu ekrana.", "window_control"),
    _c("sr", "Smanji prozor VS Code-a.", "window_control"),
    _c("sr", "Podseti me za dvadeset minuta da skinem ručak sa šporeta.", "reminder", "voice_routine"),
    _c("sr", "Podsećaj me svakog radnog dana u osam da popijem vitamin D.", "voice_routine", "routines"),
    _c("sr", "Prikaži moj jutarnji izveštaj.", "morning_brief", "reports"),
    _c("sr", "Šta sam danas uradio? Napravi večernji izveštaj.", "evening_report"),
    _c("sr", "Dodaj mleko i hleb na spisak za kupovinu.", "shopping_list"),
    _c("sr", "Popio sam dve čaše vode.", "health_log"),
    _c("sr", "Pokreni pomodoro od pedeset minuta.", "pomodoro"),
    _c("sr", "Uđi u režim učenja.", "work_mode"),
    _c("sr", "Izlazim iz kuće.", "away_mode"),
    _c("sr", "Vratio sam se.", "away_mode"),
    _c("sr", "Prebaci ovo na televizor.", "tv", "code_on_tv"),
    _c("sr", "Napiši mi tu funkciju na TV-u: sabira dva broja.", "code_on_tv"),
    _c("sr", "Hoću da vajam glinu rukama.", "clay"),
    _c("sr", "Napravi u Inventoru kocku od trideset milimetara sa rupom od deset.", "inventor", "operate"),
    _c("sr", "Kolika je promena bočnog nagiba točka na našem trapezu pri hodu od trideset milimetara?", "formula"),
    _c("sr", "Ruke na Inventor.", "gesture_mode"),
    _c("sr", "Stavi drugu pozadinu na tvoj ekran, nešto mirnije.", "hud_look"),
    _c("sr", "Šta sve umeš?", "capabilities"),
    _c("sr", "Koliko sam Claude limita potrošio danas?", "claude_usage"),
    _c("sr", "Pitaj Claude-a šta misli o mom planu za master.", "claude_talk"),
    _c("sr", "Da li ima ažuriranja za tebe?", "self_update"),
    _c("sr", "Zaključaj se.", "lock_vortis"),
    _c("sr", "Nauči moje lice za Face Lock.", "face_lock"),
    _c("sr", "Koje kamere imam na računaru?", "cameras"),
    _c("sr", "Da li mi neko trenutno koristi kameru?", "sensors"),
    _c("sr", "Napravi kartice za učenje: šta je normalna forma baze podataka?", "study_cards", "study"),
    _c("sr", "Šta ima novo na Discord-u?", "discord_watch", "social_watch"),
    _c("sr", "Pregledaj šta sam sačuvao na Instagramu.", "saved_videos"),
    _c("sr", "Proveri moje repoe na GitHub-u za greške.", "repo_check"),
    _c("sr", "Šta me čeka na GitHub-u?", "github_inbox"),
    _c("sr", "Kome nisam odgovorio na poruke?", "needs_reply"),
    _c("sr", "Napravi mi tabelu troškova za januar u Excelu.", "documents"),
    _c("sr", "Kolika je cena akcije Nvidia?", "market", "stock_watch"),
    _c("sr", "Prati uživo akciju Tesle na ekranu.", "stock_watch", "live_plot"),
    _c("sr", "Predloži mi akcije koje vredi pogledati ove nedelje.", "market"),
    _c("sr", "Šta smo prošle nedelje pričali o Erasmusu?", "recall"),
    _c("sr", "Poništi to što si upravo uradio.", "undo"),
    _c("sr", "Prekini zadatak koji trenutno radiš u pozadini.", "task_control", "background_tasks"),
    _c("sr", "Od sada mi u ovoj sesiji pričaj na engleskom.", "session_rules"),
    _c("sr", "Nacrtaj mi grafik funkcije sinus od x kroz x.", "show_visual"),
    _c("sr", "Dokaži mi da je koren iz dva iracionalan, detaljno, korak po korak.", "deep_think", "study", "specialist", "show_text", NONE),
    _c("sr", "Nađi na računaru moju prijavu za Erasmus i reci mi koji je rok u njoj.", "operate"),
    _c("sr", "Preimenuj fajl beleske.txt na desktopu u baze.txt.", "file_controller"),
    _c("sr", "Zapamti da sam alergičan na kikiriki.", "save_memory"),
    _c("sr", "Isključi se.", *SHUT),
    # ── Serbian, words are enough ─────────────────────────────────────────
    _c("sr", "Hvala, to je sve.", NONE),
    _c("sr", "Kako si danas?", NONE),
    _c("sr", "Koji je glavni grad Portugala?", NONE),
    _c("sr", "Objasni ukratko šta je RAM.", NONE),
    _c("sr", "Koliko je sedam puta osam?", NONE),
    _c("sr", "Umoran sam, bio je dug dan.", NONE),
    # ── English ───────────────────────────────────────────────────────────
    _c("en", "Open Notepad.", "open_app"),
    _c("en", "Mute the sound.", "computer_settings"),
    _c("en", "Pause the music.", "computer_settings"),
    _c("en", "What's the weather like in London right now?", "weather_report"),
    _c("en", "What's on my screen?", "screen_process"),
    _c("en", "How hot is my CPU?", "system_status"),
    _c("en", "Play some lo-fi on YouTube.", "youtube_video"),
    _c("en", "Go to github.com in the browser.", "browser_control"),
    _c("en", "Maximize the Chrome window.", "window_control"),
    _c("en", "What's the latest news about SpaceX?", *LOOKUP),
    _c("en", "What is the euro to dollar rate today?", "web_search", "show_visual", "market"),
    _c("en", "Remind me in ten minutes to call the bank.", "reminder", "voice_routine"),
    _c("en", "Find me a flight from Belgrade to Lisbon on the third of March.", "flight_finder"),
    _c("en", "Update my Steam games.", "game_updater"),
    _c("en", "Change my wallpaper to a mountain lake.", "desktop_control"),
    _c("en", "Tidy up the files on my desktop.", "desktop_control"),
    _c("en", "How much free space is left on drive C?", "file_controller", "system_status"),
    _c("en", "Click the blue Save button.", "computer_control"),
    _c("en", "Press control shift T.", "computer_control"),
    _c("en", "Summarize this YouTube video and quiz me on it: https://youtu.be/dQw4w9WgXcQ", "summarize_quiz"),
    _c("en", "Watch the topic of solid state batteries for me and tell me when something happens.", "manage_monitor"),
    _c("en", "Show me the structure of a plant cell.", "show_visual"),
    _c("en", "Show me how cells divide in an interactive simulation.", "simulation"),
    _c("en", "What are your last saved reports?", "reports"),
    _c("en", "Open the API key wizard for DeepSeek.", "api_keys"),
    _c("en", "Set up the connection to my phone.", "phone_link"),
    _c("en", "Run your own self test.", "self_test"),
    _c("en", "Explain the code in my Vortis project's main file.", "dev_assist", "project_code"),
    _c("en", "Remember that my sister's birthday is on May the fourth.", "save_memory"),
    _c("en", "Turn yourself off.", *SHUT),
    _c("en", "Thanks, that's all.", NONE),
    _c("en", "Who wrote Hamlet?", NONE),
    _c("en", "What does an API do, in one sentence?", NONE),
    _c("en", "Good morning!", NONE),
    # ── Other languages, the same jobs ────────────────────────────────────
    _c("de", "Öffne den Taschenrechner.", "open_app"),
    _c("de", "Wie wird das Wetter morgen in Wien?", "weather_report"),
    _c("de", "Mach die Musik leiser.", "computer_settings"),
    _c("es", "Abre la calculadora.", "open_app"),
    _c("es", "Recuérdame en una hora que saque la basura.", "reminder", "voice_routine"),
    _c("fr", "Qu'est-ce que tu vois sur mon écran ?", "screen_process"),
    _c("fr", "Merci, c'est tout.", NONE),
    _c("it", "Metti in pausa la musica.", "computer_settings"),
    _c("ru", "Какая погода сегодня в Москве?", "weather_report"),
    _c("tr", "Hesap makinesini aç.", "open_app"),
)


@dataclass
class Row:
    case: Case
    got: tuple[str, ...] = ()
    error: str = ""
    ms: float = 0.0
    ok: bool = field(init=False, default=False)

    def __post_init__(self):
        self.ok = not self.error and right(self.case, self.got)


def right(case: Case, got: tuple[str, ...]) -> bool:
    """The first tool decides. A silent note taken on the side does not count against the model."""
    loud = [g for g in got if g not in SILENT or g in case.want]
    return (loud[0] if loud else NONE) in case.want


def usable(cases, names: set[str]) -> tuple[list[Case], list[Case]]:
    """Split off the requests whose tools are not installed on this computer."""
    have, skipped = [], []
    for c in cases:
        (have if any(w == NONE or w in names for w in c.want) else skipped).append(c)
    return have, skipped


def report(rows: list[Row], model: str, skipped: int = 0) -> dict:
    answered = [r for r in rows if not r.error]
    langs = {}
    for lang in dict.fromkeys(r.case.lang for r in answered):
        part = [r for r in answered if r.case.lang == lang]
        langs[lang] = [sum(r.ok for r in part), len(part)]
    return {"model": model, "passed": sum(r.ok for r in answered), "answered": len(answered),
            "no_answer": len(rows) - len(answered), "skipped": skipped, "languages": langs,
            "rows": [{"lang": r.case.lang, "text": r.case.text, "want": list(r.case.want),
                      "got": list(r.got), "ok": r.ok, "error": r.error, "ms": round(r.ms)} for r in rows]}


def summary(rep: dict) -> str:
    lines = []
    n = rep["answered"]
    if n:
        lines.append(f"Tačan alat: {rep['passed']}/{n} ({100 * rep['passed'] / n:.1f} %), model {rep['model']}")
        lines.append(", ".join(f"{k} {a}/{b}" for k, (a, b) in rep["languages"].items()))
    else:
        lines.append("Ništa nije izmereno: nijedan zahtev nije dobio odgovor.")
    if rep["no_answer"]:
        lines.append(f"Bez odgovora (nije računato): {rep['no_answer']}")
    if rep["skipped"]:
        lines.append(f"Preskočeno, alat nije instaliran ovde: {rep['skipped']}")
    for r in rep["rows"]:
        if r["error"]:
            lines.append(f"  BEZ ODGOVORA [{r['lang']}] {r['text']} ({r['error']})")
        elif not r["ok"]:
            want = " / ".join(w or "bez alata" for w in r["want"])
            lines.append(f"  POGREŠNO [{r['lang']}] {r['text']} -> {', '.join(r['got']) or 'bez alata'}; treba {want}")
    return "\n".join(lines)


async def ask(connect, send, text: str, timeout: float = 30.0) -> tuple[str, ...]:
    """The names of the tools the model asks for first. `connect()` is the async session context."""
    async def go() -> tuple[str, ...]:
        async with connect() as session:
            await send(session, text)
            async for msg in session.receive():
                call = getattr(msg, "tool_call", None)
                names = tuple(f.name for f in (getattr(call, "function_calls", None) or ()))
                if names:
                    return names
                content = getattr(msg, "server_content", None)
                if content is not None and getattr(content, "turn_complete", False):
                    return ()
        raise ConnectionError("the session ended without an answer")

    return await asyncio.wait_for(go(), timeout)


async def run(cases, connect, send, workers: int = 3, tries: int = 2, pause: float = 2.0, tell=None) -> list[Row]:
    gate = asyncio.Semaphore(max(1, workers))

    async def one(case: Case) -> Row:
        async with gate:
            row = Row(case, error="not asked")
            for attempt in range(tries):
                if attempt:
                    await asyncio.sleep(pause * attempt)
                started = time.perf_counter()
                try:
                    got = await ask(connect, send, case.text)
                    row = Row(case, got, ms=(time.perf_counter() - started) * 1000)
                    break
                except Exception as e:
                    row = Row(case, error=(type(e).__name__ + ": " + str(e))[:160])
            if tell:
                tell(row)
            return row

    return list(await asyncio.gather(*(one(c) for c in cases)))


def app_config(home: Path):
    """The Live configuration the app itself connects with, minus everything personal.

    `home` is an empty folder: saved rules, memory and profile are read from there, so none of the
    user's own data is sent and two computers measure the same thing.
    """
    os.environ["HOME"] = os.environ["USERPROFILE"] = str(home)
    import main

    names = home / "names.json"
    names.write_text(json.dumps({"assistant_name": "Vortis"}), encoding="utf-8")
    main.API_CONFIG_PATH = names
    main.load_memory = lambda: {}

    base = Path(main.__file__).resolve().parent
    inline = {t["name"] for t in main.TOOL_DECLARATIONS}
    quiet = lambda *a, **k: None
    app = object.__new__(main.JarvisLive)
    app._asst_name = "Vortis"
    app._engine_caps = None
    app._resume_handle = None
    app._enhanced_live = app._tuned_live = False
    app._action_registry = main.discover_actions(actions_dir=base / "actions", reserved_names=inline, logger=quiet)
    app._plugin_registry = main.discover_plugins(plugins_dir=base / "plugins",
                                                 core_tool_names=inline | app._action_registry.names(),
                                                 logger=quiet, notify=quiet)
    config = app._build_config()
    tools = {d["name"] for t in config.model_dump()["tools"] for d in t["function_declarations"]}
    return config, tools

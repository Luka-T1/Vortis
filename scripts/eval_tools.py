"""How often the assistant picks the right tool, measured on the real model.

  python scripts/eval_tools.py                 all requests, 3 at a time
  python scripts/eval_tools.py --only sr       one language
  python scripts/eval_tools.py --limit 20      the first 20 (saves the free quota)
  python scripts/eval_tools.py --list          print the requests, ask nothing

Needs the Gemini key that Vortis already uses. No tool is ever run and nothing personal is sent.
The report goes to ~/.vortis/tests.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main(argv: list[str]) -> int:
    sys.path.insert(0, str(ROOT))
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Tool choice accuracy")
    ap.add_argument("--only", default="", help="language code, e.g. sr")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--workers", type=int, default=3)
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)

    from core.evalset import tool_choice as T

    cases = [c for c in T.CASES if not args.only or c.lang == args.only]
    if args.limit > 0:
        cases = cases[:args.limit]
    if args.list:
        for c in cases:
            print(f"[{c.lang}] {c.text} -> {' / '.join(w or 'bez alata' for w in c.want)}")
        return 0

    from core import gemini

    # Read before the home folder is swapped for an empty one.
    key, model = gemini.api_key(), gemini.live_model()
    if not key:
        print("Nema Gemini ključa, pa nije ništa izmereno.")
        return 2
    reports = Path.home() / ".vortis" / "tests"

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as home:
        config, tools = T.app_config(Path(home))
        from google import genai

        def connect():
            client = genai.Client(api_key=key, http_options={"api_version": "v1beta"})
            return client.aio.live.connect(model=model, config=config)

        async def send(session, text):
            if gemini.realtime_text(model):
                await session.send_realtime_input(text=text)
            else:
                await session.send_client_content(turns={"role": "user", "parts": [{"text": text}]}, turn_complete=True)

        have, skipped = T.usable(cases, tools)
        print(f"{len(have)} zahteva, {len(tools)} alata, {model}")
        rows = asyncio.run(T.run(have, connect, send, args.workers,
                                 tell=lambda r: print("." if r.ok else "?" if r.error else "x", end="", flush=True)))
        print()

    rep = T.report(rows, model, len(skipped))
    rep["at"] = datetime.now().isoformat(timespec="seconds")
    reports.mkdir(parents=True, exist_ok=True)
    path = reports / f"tools-{datetime.now():%Y%m%d-%H%M%S}.json"
    path.write_text(json.dumps(rep, ensure_ascii=False, indent=1), encoding="utf-8")
    print(T.summary(rep))
    print(f"Izveštaj: {path}")
    return 0 if rep["answered"] and not rep["no_answer"] else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))

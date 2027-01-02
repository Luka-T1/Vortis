from __future__ import annotations

import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

from core.files import atomic_write

TOOLS_DIR = Path(__file__).resolve().parent / "tools"
HOME = Path.home() / ".vortis"
TRADER = HOME / "trader"
CONFIG = TRADER / "config.json"
HALT = TRADER / "state" / "halt"
TIMEOUT = 240.0
LIMIT = 8000

SCRIPTS = {
    "scanner": "trader-scanner/scan.py",
    "news": "trader-news/news.py",
    "entry": "trader-entry/entry.py",
    "exit": "trader-exit/exit.py",
    "timemachine": "trader-timemachine/timemachine.py",
    "budget": "trader-budget/size.py",
    "risk": "trader-risk/check.py",
    "ticket": "trader-broker/ticket.py",
    "alerts": "trader-alerts/alerts.py",
    "analyst": "trader-analyst/facts.py",
    "pelosi": "trader-pelosi/ptr.py",
}
MODEL_BLOCKED = {"ticket": {"approve", "decline", "result", "fill"}}

DEFAULTS = {
    "budget": 500,
    "cash_buffer_pct": 10,
    "max_position_pct": 80,
    "max_order_usd": 400,
    "min_order_usd": 5,
    "max_loss_per_trade_usd": 10,
    "max_daily_loss_usd": 25,
    "max_trades_per_day": 2,
    "max_orders_per_day": 6,
    "min_reward_risk": 1.0,
    "require_stop": True,
    "no_entries_before": "09:45",
    "no_entries_after": "15:30",
    "flat_by": "15:55",
    "fractional": False,
    "broker": "alpaca",
    "paper": True,
    "blocked": [],
    "allow_options": False,
    "allow_margin": False,
    "allow_short": False,
    "pdt_guard": False,
    "sec_user_agent": "",
}


class MarketError(RuntimeError):
    pass


def ensure_config() -> dict:
    (TRADER / "state").mkdir(parents=True, exist_ok=True)
    if not CONFIG.exists():
        atomic_write(CONFIG, json.dumps(DEFAULTS, indent=2))
    try:
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
    except Exception as e:
        raise MarketError(f"{CONFIG} is not valid JSON: {e}") from e
    return {**DEFAULTS, **cfg}


def _python() -> str:
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe" and exe.with_name("python.exe").exists():
        return str(exe.with_name("python.exe"))
    return str(exe)


def _env(cfg: dict) -> dict:
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("APCA_")}
    env["PYTHONIOENCODING"] = "utf-8"
    ua = str(cfg.get("sec_user_agent") or "").strip()
    if ua and "SEC_USER_AGENT" not in env:
        env["SEC_USER_AGENT"] = ua
    return env


def run(tool: str, args: list[str] | str = (), timeout: float = TIMEOUT) -> tuple[int, str]:
    if tool not in SCRIPTS:
        raise MarketError(f"unknown market tool {tool!r}; use one of {', '.join(SCRIPTS)}")
    argv = shlex.split(args, posix=True) if isinstance(args, str) else list(args)
    cfg = ensure_config()
    cmd = [_python(), "-I", str(TOOLS_DIR / SCRIPTS[tool]), *argv]
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, cwd=str(HOME), env=_env(cfg),
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        return 124, f"{tool} stopped after {timeout:.0f} s"
    out = (done.stdout or "").strip()
    err = (done.stderr or "").strip()
    if err:
        out = (out + "\n" if out else "") + err[-1500:]
    if len(out) > LIMIT:
        out = out[:LIMIT] + "\n... (cut)"
    return done.returncode, out


_UNSAFE = re.compile(r"(^|[\\/])\.\.([\\/]|$)|^[\\/]|^[a-zA-Z]:|^~")


def check_model_args(tool: str, argv: list[str]) -> None:
    if argv and argv[0] in MODEL_BLOCKED.get(tool, set()):
        raise MarketError(f"'{tool} {argv[0]}' is done only through the on-screen confirmation")
    for a in argv:
        for part in a.split("=", 1):
            if _UNSAFE.search(part.strip()):
                raise MarketError("paths must stay inside the trader folder")


def model_tool(args: dict) -> str:
    tool = str(args.get("tool") or "").strip().lower()
    raw = str(args.get("args") or "")
    try:
        argv = shlex.split(raw, posix=True)
        check_model_args(tool, argv)
        code, out = run(tool, argv)
    except (MarketError, ValueError) as e:
        return f"error: {e}"
    return f"exit {code}\n{out}" if out else f"exit {code}"


def halted() -> bool:
    return HALT.exists()


def halt(on: bool) -> None:
    HALT.parent.mkdir(parents=True, exist_ok=True)
    if on:
        HALT.write_text("halted by voice\n", encoding="utf-8")
    elif HALT.exists():
        HALT.unlink()


def ticket(index: int, *files: str) -> dict:
    code, out = run("ticket", ["show", "--index", str(index), "--json", *files])
    start = out.find("{")
    if start < 0:
        raise MarketError(out or "no ticket")
    try:
        data, _ = json.JSONDecoder().raw_decode(out[start:])
    except ValueError as e:
        raise MarketError(f"could not read the ticket: {e}") from e
    return data


DESCRIPTION = (
    "Run one of the day-trading tools on free public data (Yahoo Finance, Nasdaq Trader, SEC "
    "EDGAR, House Clerk). Files go to the trader/ folder and each tool reads what the previous one "
    "wrote. tool is one of: " + ", ".join(SCRIPTS) + ". args is the command line after the script, "
    "for example: scanner 'orb --at 10:15', scanner 'daily', news '--tickers TSLA --hours 12', "
    "entry 'check TSLA --setup orb', exit 'plan --stop or-mid --target 1R --write', "
    "timemachine 'run --write', budget '--write', risk '', ticket 'show', alerts 'quote TSLA', "
    "alerts 'add --from-plan', alerts 'check', analyst 'TSLA', pelosi 'index --member pelosi'. "
    "Run a tool with --help first when you are unsure of its options. Placing, approving or "
    "recording orders is not available here."
)
SCHEMA = {"type": "object", "properties": {
    "tool": {"type": "string", "enum": list(SCRIPTS)},
    "args": {"type": "string", "description": "Arguments after the script name"}},
    "required": ["tool"]}


def register() -> None:
    from core import specialists

    specialists.register(specialists.Tool("market", DESCRIPTION, SCHEMA, model_tool))

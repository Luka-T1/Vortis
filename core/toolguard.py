"""A time limit for the tools that only read, so a hung request cannot leave a turn silent.

Tools that change something are never cut off: their thread would carry on and the answer
would claim a failure that did not happen.
"""
from __future__ import annotations

import asyncio

LIMITS = {"weather_report": 60.0, "web_search": 90.0}
FILE_READS = ("list", "read", "find", "largest", "disk_usage", "info")
FILE_LIMIT = 60.0


def limit_for(name: str, args: dict) -> float | None:
    if name == "file_controller":
        return FILE_LIMIT if str(args.get("action", "")).lower().strip() in FILE_READS else None
    return LIMITS.get(name)


async def bounded(name: str, args: dict, pending):
    limit = limit_for(name, args)
    if limit is None:
        return await pending
    try:
        return await asyncio.wait_for(pending, limit)
    except asyncio.TimeoutError:
        return (f"Tool '{name}' failed: no answer after {limit:.0f} seconds. "
                f"Say so; do not guess the answer and do not call it again unless the user asks.")

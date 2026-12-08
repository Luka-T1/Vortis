"""Startup banner — Vortis wordmark + tagline."""

from __future__ import annotations

_WORDMARK = (
    "__     __         _   _",
    "\\ \\   / /__  _ __| |_(_)___",
    " \\ \\ / / _ \\| '__| __| / __|",
    "  \\ V / (_) | |  | |_| \\__ \\",
    "   \\_/ \\___/|_|   \\__|_|___/",
)

_TAGLINE = "A local-first personal assistant"


def print_banner(quiet: bool = False) -> None:
    """Print the Vortis startup banner. No-op when quiet."""
    if quiet:
        return
    try:
        from rich.console import Console

        console = Console()
        for line in _WORDMARK:
            console.print(line, style="bold bright_blue", highlight=False, markup=False)
        console.print(f"      {_TAGLINE}", style="cyan", highlight=False, markup=False)
        console.print()
    except ImportError:
        for line in _WORDMARK:
            print(line)
        print(f"      {_TAGLINE}")
        print()

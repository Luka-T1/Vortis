from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLAG = "VORTIS_SEND_ENABLED"
ENV_FILES = (ROOT / ".env", Path.home() / ".vortis" / "cloud-keys.env")


class SendBlocked(RuntimeError):
    pass


def _file_value() -> str:
    for path in ENV_FILES:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        for line in lines:
            key, sep, value = line.partition("=")
            if sep and key.strip() == FLAG:
                return value.strip().strip("\"'")
    return ""


def under_test() -> bool:
    return "pytest" in sys.modules or bool(os.environ.get("PYTEST_CURRENT_TEST"))


def switch_reason() -> str:
    value = os.environ.get(FLAG) or _file_value()
    if value.strip() != "1":
        return f"sending is switched off ({FLAG} is not 1), nothing was sent"
    return ""


def ui_reason() -> str:
    if under_test():
        return "sending through the real interface is disabled while tests run, nothing was sent"
    return switch_reason()


def require_ui() -> None:
    reason = ui_reason()
    if reason:
        raise SendBlocked(reason)

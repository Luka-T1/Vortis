from __future__ import annotations

import os
import shutil
import threading
import time
from pathlib import Path

RETRIES = 5


def atomic_write(path: Path, text: str) -> None:
    path = Path(os.path.realpath(path))
    tmp = path.with_name(f"{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        if os.name != "nt" and path.exists():
            shutil.copymode(path, tmp)
        for attempt in range(RETRIES):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:
                if attempt == RETRIES - 1:
                    raise
                time.sleep(0.05 * (attempt + 1))
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass

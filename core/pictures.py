from __future__ import annotations

from pathlib import Path
from typing import Optional

from core.user_dirs import folder as _user_folder

IMAGE_TYPES = (".png", ".jpg", ".jpeg", ".bmp")
REF_DIR = _user_folder("documents") / "Vortis" / "Inventor" / "refs"


def newest_image(dirs=None) -> Optional[Path]:
    dirs = dirs or (REF_DIR, _user_folder("pictures"), _user_folder("downloads"), _user_folder("desktop"))
    best = None
    for d in dirs:
        try:
            for f in Path(d).iterdir():
                if f.suffix.lower() in IMAGE_TYPES and f.is_file():
                    if best is None or f.stat().st_mtime > best.stat().st_mtime:
                        best = f
        except OSError:
            continue
    return best

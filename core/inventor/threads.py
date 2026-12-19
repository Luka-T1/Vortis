"""ISO metric thread designations (M3..M20, coarse and fine, class 6H/6g)."""
from __future__ import annotations

from core.inventor.ops import ModelError

THREAD_TYPE = "ISO Metric profile"
COARSE = {3: 0.5, 4: 0.7, 5: 0.8, 6: 1.0, 8: 1.25, 10: 1.5, 12: 1.75, 14: 2.0, 16: 2.0, 20: 2.5}
FINE = {3: 0.35, 4: 0.5, 5: 0.5, 6: 0.75, 8: 1.0, 10: 1.25, 12: 1.25, 14: 1.5, 16: 1.5, 20: 1.5}


def pitch_text(p: float) -> str:
    return f"{p:g}"


def parse(size) -> int:
    t = str(size).strip().upper().lstrip("M").replace(",", ".")
    try:
        d = float(t)
    except ValueError as e:
        raise ModelError(f"thread size '{size}' is not metric like M6") from e
    if d != int(d) or int(d) not in COARSE:
        raise ModelError(f"thread size M{t} is not supported; use one of "
                         + ", ".join(f"M{k}" for k in sorted(COARSE)))
    return int(d)


def designation(size, pitch="coarse") -> tuple[int, float, str]:
    d = parse(size)
    if isinstance(pitch, str) and pitch.lower() in ("coarse", "", "regular"):
        pv = COARSE[d]
    elif isinstance(pitch, str) and pitch.lower() == "fine":
        pv = FINE[d]
    else:
        try:
            pv = float(str(pitch).replace(",", "."))
        except ValueError as e:
            raise ModelError(f"pitch '{pitch}' must be coarse, fine or a number in mm") from e
    return d, pv, f"M{d}x{pitch_text(pv)}"


def validate(app, internal: bool, desig: str, size: int, cls: str) -> None:
    """Check against Inventor's own thread table so a wrong pitch or class is refused."""
    q = app.GeneralOptions.ThreadTableQuery
    nominal = str(size)
    avail = [str(x) for x in q.GetAvailableDesignations(internal, THREAD_TYPE, nominal)]
    if desig not in avail:
        raise ModelError(f"Inventor has no thread {desig}; for M{size} it offers: {', '.join(avail)}")
    classes = [str(x) for x in q.GetAvailableClasses(internal, THREAD_TYPE, desig)]
    if cls not in classes:
        raise ModelError(f"class {cls} does not exist for {desig}; use one of: {', '.join(classes)}")

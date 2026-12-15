import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WATCHED = re.compile(r"^(core|actions|plugins|providers)/.+\.py$")


def missing(added: list[str], tests: dict[str, str]) -> list[str]:
    out = []
    for name in added:
        path = Path(name)
        if WATCHED.match(name) and path.name != "__init__.py":
            if not any(re.search(rf"\b{re.escape(path.stem)}\b", text) for text in tests.values()):
                out.append(name)
    return out


def main() -> int:
    added = subprocess.run(["git", "diff", "--cached", "--name-only", "--diff-filter=A"], cwd=ROOT,
                           capture_output=True, text=True, check=True).stdout.split()
    tests = {p.name: p.read_text(encoding="utf-8", errors="replace") for p in (ROOT / "tests").glob("test_*.py")}
    left = missing(added, tests)
    for name in left:
        print(f"{name}: novi modul nema test")
    return 1 if left else 0


if __name__ == "__main__":
    sys.exit(main())

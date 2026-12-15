import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import selftests

if __name__ == "__main__":
    sys.exit(0 if selftests.daily().ok else 1)

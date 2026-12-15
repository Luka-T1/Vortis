import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import selftests
from core.basictest import daily

if __name__ == "__main__":
    basic, text = daily.run()
    print(text)
    area = selftests.daily().ok
    sys.exit(0 if basic and area else 1)

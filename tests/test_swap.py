import sys

import pytest

from core import swap


def test_reading_is_a_percentage():
    assert 0.0 <= swap.percent() <= 100.0


@pytest.mark.skipif(sys.platform != "win32", reason="Windows reading")
def test_windows_reading_agrees_with_psutil():
    import psutil

    assert abs(swap.percent() - psutil.swap_memory().percent) < 3.0

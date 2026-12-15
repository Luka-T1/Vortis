from PyQt6.QtCore import Qt

from gui.presence import clear_minimized


def test_clear_minimized_keeps_maximized_and_marks_active():
    state = Qt.WindowState.WindowMinimized | Qt.WindowState.WindowMaximized
    out = Qt.WindowState(clear_minimized(state))
    assert not out & Qt.WindowState.WindowMinimized
    assert out & Qt.WindowState.WindowMaximized
    assert out & Qt.WindowState.WindowActive


def test_clear_minimized_on_plain_state():
    assert Qt.WindowState(clear_minimized(Qt.WindowState.WindowNoState)) == Qt.WindowState.WindowActive

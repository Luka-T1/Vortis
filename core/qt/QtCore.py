"""QtCore under the name Academy plugins import. See core/qt/__init__.py."""
from PyQt6 import QtCore as _real

Signal, Slot, Property = _real.pyqtSignal, _real.pyqtSlot, _real.pyqtProperty

__all__ = [n for n in dir(_real) if not n.startswith("_")] + ["Signal", "Slot", "Property"]


def __getattr__(name):
    return getattr(_real, name)

"""QtMultimediaWidgets under the name Academy plugins import. See core/qt/__init__.py."""
from PyQt6 import QtMultimediaWidgets as _real

__all__ = [n for n in dir(_real) if not n.startswith("_")]


def __getattr__(name):
    return getattr(_real, name)

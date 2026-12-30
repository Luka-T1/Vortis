"""
core/qt - the Qt binding of this program under the names Academy plugins import.

    from core.qt.QtCore import QTimer, Qt, Signal, Slot
    from core.qt import isdeleted, image_buffer, BINDING

Vortis runs on PyQt6 and nothing else, so that is what a plugin gets: two copies of Qt in one
process crash on the first widget they share.

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0.
"""
from __future__ import annotations

import importlib

BINDING = "PyQt6"


def module(name: str):
    """The binding's own module, e.g. module("QtGui")."""
    return importlib.import_module(f"{BINDING}.{name}")


def isdeleted(obj) -> bool:
    """True when the C++ object behind `obj` is gone."""
    from PyQt6 import sip
    return sip.isdeleted(obj)


def image_buffer(img):
    """A QImage's pixels as a read-only buffer of `img.sizeInBytes()` bytes."""
    ptr = img.constBits()
    ptr.setsize(img.sizeInBytes())
    return ptr


def set_uniform(program, name: str, *values) -> None:
    """QOpenGLShaderProgram.setUniformValue, by the uniform's location."""
    program.setUniformValue(program.uniformLocation(name), *values)

"""Where the window lives when nobody is looking: tray icon, single instance,
and the hidden start that waits for the wake word."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable, Optional

from PyQt6.QtCore import QEvent, QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QIcon
from PyQt6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from core.shortcut import APP_ID

ICON = Path(__file__).resolve().parent.parent / "config" / "vortis.ico"


def claim_identity() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception as e:
        print(f"[Presence] app id: {e}")


def app_icon() -> QIcon:
    return QIcon(str(ICON)) if ICON.exists() else QIcon()


def start_mode() -> str:
    return os.environ.get("VORTIS_START", "show")


def clear_minimized(state) -> int:
    minimized = Qt.WindowState.WindowMinimized.value
    return (int(state.value) & ~minimized) | Qt.WindowState.WindowActive.value


class Presence(QObject):
    command = pyqtSignal(str)

    def __init__(self, window, on_wake: Optional[Callable[[], None]] = None):
        super().__init__(window)
        self.window = window
        self.on_wake = on_wake
        self.on_sleep: Optional[Callable[[], None]] = None
        self.on_basic_test: Optional[Callable[[], None]] = None
        self.command.connect(self._handle)
        window.installEventFilter(self)
        app = QApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(lambda: print("[Presence] the app is quitting", flush=True))
        self.tray: Optional[QSystemTrayIcon] = None
        self._paused: list = []
        self._closing = False
        self.server = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._build_tray()
        try:
            from core import instance

            self.server, waiting = instance.adopt(self.command.emit)
            for cmd in dict.fromkeys("front" if c in ("show", "toggle") else c for c in waiting):
                QTimer.singleShot(0, lambda c=cmd: self._handle(c))
        except Exception as e:
            print(f"[Presence] instance server: {e}")

    def _build_tray(self) -> None:
        tray = QSystemTrayIcon(app_icon(), self)
        tray.setToolTip("Vortis")
        menu = QMenu()
        for label, cmd in (("Show", "show"), ("Sleep", "sleep"), ("Quit", "quit")):
            act = QAction(label, menu)
            act.triggered.connect(lambda _=False, c=cmd: self._handle(c))
            menu.addAction(act)
        tray.setContextMenu(menu)
        tray.activated.connect(self._on_tray)
        tray.show()
        self._menu = menu
        self.tray = tray

    def _on_tray(self, reason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger,
                      QSystemTrayIcon.ActivationReason.DoubleClick):
            self._handle("toggle")

    def eventFilter(self, obj, event) -> bool:
        if obj is self.window and event.type() == QEvent.Type.Close:
            who = "from outside (close button, Alt+F4 or the taskbar)" if event.spontaneous() else "by the program"
            print(f"[Presence] window closed {who}", flush=True)
            if not self._closing:
                self._closing = True
                QTimer.singleShot(0, QApplication.instance().quit)
        return False

    def _quiet_timers(self) -> None:
        """Nothing of a hidden, sleeping window needs to tick."""
        if not self._paused:
            self._paused = [t for t in self.window.findChildren(QTimer) if t.isActive() and not t.isSingleShot()]
            for t in self._paused:
                t.stop()

    def present(self) -> None:
        for t in self._paused:
            t.start()
        self._paused = []
        w = self.window
        if w.isMinimized() or not w.isVisible():
            w.showMaximized()
        w.show()
        w.setWindowState(Qt.WindowState(clear_minimized(w.windowState())))
        w.raise_()
        w.activateWindow()

    def _handle(self, cmd: str) -> None:
        if cmd == "quit":
            print("[Presence] quit asked for by the tray or another copy", flush=True)
            self._closing = True
            QApplication.instance().quit()
            return
        if cmd == "background":
            return
        if cmd == "front":
            self.present()
            return
        if cmd == "hide":
            self.window.hide()
            self._quiet_timers()
            return
        if cmd == "testiraj-osnovno":
            if self.on_basic_test:
                self.on_basic_test()
            return
        if cmd == "sleep":
            if self.on_sleep:
                self.on_sleep()
            return
        if cmd == "toggle" and self.window.isVisible() and self.window.isActiveWindow():
            self.window.hide()
            return
        self.present()
        if self.on_wake:
            self.on_wake()

    def close(self) -> None:
        if self.server:
            self.server.close()
        if self.tray:
            self.tray.hide()

"""gui/lock_screen.py - covers the window while core/inputlock is held and a PIN is set.

Nothing under it can be clicked, typed into or tabbed to: its siblings are
disabled while it shows and given back exactly as they were. The PIN is typed
into password fields only; it is never shown, logged or put into the HUD state
that the TV and the phone copy.

Adapted from MARK 58 - JARVIS (c) 2026 FatihMakes, CC BY-NC 4.0.
"""
from __future__ import annotations

from PyQt6.QtCore import QEvent, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                             QVBoxLayout, QWidget)

from core import inputlock
from gui.style import btn_css, hud_font
from gui.theme import C


def _field(hint: str) -> QLineEdit:
    f = QLineEdit()
    f.setEchoMode(QLineEdit.EchoMode.Password)
    f.setPlaceholderText(hint)
    f.setFont(hud_font(11))
    f.setMinimumHeight(36)
    f.setStyleSheet(f"QLineEdit {{ background: {C.DARK}; color: {C.TEXT}; "
                    f"border: 1px solid {C.BORDER_B}; padding: 6px 10px; }}")
    return f


def _label(text: str, size: int, color: str, bold: bool = False) -> QLabel:
    w = QLabel(text)
    w.setFont(hud_font(size, QFont.Weight.Bold if bold else QFont.Weight.Normal))
    w.setAlignment(Qt.AlignmentFlag.AlignCenter)
    w.setWordWrap(True)
    w.setStyleSheet(f"color: {color}; background: transparent;")
    return w


class LockScreen(QWidget):
    _changed = pyqtSignal()                 # core/inputlock calls from any thread
    _KEEP_MS = 400

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.hide()
        self._disabled: list[QWidget] = []
        lay = QVBoxLayout(self)
        lay.setContentsMargins(40, 40, 40, 40)
        lay.setSpacing(16)
        lay.addStretch(1)
        lay.addWidget(_label("LOCKED", 26, C.PRI, True))
        self._why = _label("", 12, C.TEXT_MED)
        lay.addWidget(self._why)
        row = QHBoxLayout()
        row.setSpacing(8)
        self._pin = _field("PIN")
        self._pin.setFixedWidth(260)
        self._pin.returnPressed.connect(self._try)
        go = QPushButton("UNLOCK")
        go.setFixedSize(110, 36)
        go.setFont(hud_font(10, QFont.Weight.Bold))
        go.setStyleSheet(btn_css("primary", "center"))
        go.clicked.connect(self._try)
        row.addStretch(1)
        row.addWidget(self._pin)
        row.addWidget(go)
        row.addStretch(1)
        lay.addLayout(row)
        self._msg = _label("", 11, C.RED)
        lay.addWidget(self._msg)
        lay.addStretch(2)

        self._keeper = QTimer(self)
        self._keeper.timeout.connect(self._keep)
        self._changed.connect(self._refresh)
        self._listener = lambda _held: self._emit()
        inputlock.on_change(self._listener)
        parent.installEventFilter(self)
        if inputlock.held():
            QTimer.singleShot(0, self._refresh)

    def _emit(self) -> None:
        try:
            self._changed.emit()
        except RuntimeError:
            pass                            # the window is gone

    def _refresh(self) -> None:
        if inputlock.held() and inputlock.has_pin():
            self._cover()
        else:
            self._uncover()

    def _cover(self) -> None:
        for w in QApplication.topLevelWidgets():
            if isinstance(w, QDialog) and w.isVisible():
                w.reject()
        self._why.setText(self._reason())
        self.setGeometry(self.parentWidget().rect())
        self.show()
        self.raise_()
        self._disable_rest()
        self._pin.setFocus(Qt.FocusReason.OtherFocusReason)
        self._keeper.start(self._KEEP_MS)

    def _uncover(self) -> None:
        self._keeper.stop()
        self.hide()
        self._pin.clear()
        self._msg.clear()
        for w in self._disabled:
            try:
                w.setEnabled(True)
            except RuntimeError:
                pass                        # gone meanwhile
        self._disabled = []

    @staticmethod
    def _reason() -> str:
        owner, why = inputlock.holder()
        if owner == inputlock.MANUAL:
            return "Your PIN opens it."
        return f"{why[:1].upper()}{why[1:]}. It opens when I see you, or with your PIN."

    def _disable_rest(self) -> None:
        for w in self.parentWidget().findChildren(
                QWidget, options=Qt.FindChildOption.FindDirectChildrenOnly):
            if w is not self and w.isEnabled():
                w.setEnabled(False)
                self._disabled.append(w)

    def _keep(self) -> None:
        """Something opened later goes under it, and a released lock never leaves it up."""
        if not inputlock.held():
            self._uncover()
            return
        self.raise_()
        self._disable_rest()
        wait = inputlock.wait_seconds()
        if wait:
            self._msg.setText(f"Too many wrong tries. Wait {wait} s.")
        elif self._msg.text().startswith("Too many"):
            self._msg.clear()

    def _try(self) -> None:
        typed = self._pin.text()
        self._pin.clear()
        if not typed.strip():
            return
        if inputlock.unlock(typed):
            self._refresh()
            return
        self._msg.setText("That is not the PIN.")
        self._keep()

    def eventFilter(self, obj, event):
        if obj is self.parentWidget() and event.type() == QEvent.Type.Resize and self.isVisible():
            self.setGeometry(obj.rect())
        return super().eventFilter(obj, event)

    def keyPressEvent(self, e):
        e.accept()                          # nothing passes to the window

    def mousePressEvent(self, e):
        e.accept()

    def paintEvent(self, _e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(1, 4, 12))
        pen = QPen(QColor(C.PRI))
        pen.setWidthF(2.0)
        p.setPen(pen)
        r = QRectF(self.rect()).adjusted(14, 14, -14, -14)
        n = int(min(46.0, r.width() / 6, r.height() / 6))
        for x, y, dx, dy in ((r.left(), r.top(), 1, 1), (r.right(), r.top(), -1, 1),
                             (r.left(), r.bottom(), 1, -1), (r.right(), r.bottom(), -1, -1)):
            p.drawLine(int(x), int(y), int(x + dx * n), int(y))
            p.drawLine(int(x), int(y), int(x), int(y + dy * n))
        p.end()


class PinDialog(QDialog):
    """Set or change the PIN."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Unlock PIN")
        self.setStyleSheet(f"QDialog {{ background: {C.BG}; }}")
        self.setMinimumWidth(380)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 20)
        lay.setSpacing(10)
        lay.addWidget(_label("UNLOCK PIN", 14, C.PRI, True))
        lay.addWidget(_label("At least 4 characters. It opens the lock screen when Face Lock "
                             "does not see you, and lets you lock Vortis yourself.", 10, C.TEXT_MED))
        self.current = _field("Current PIN")
        self.current.setVisible(inputlock.has_pin())
        self.new, self.again = _field("New PIN"), _field("New PIN again")
        for f in (self.current, self.new, self.again):
            f.returnPressed.connect(self.save)
            lay.addWidget(f)
        self.msg = _label("", 10, C.RED)
        lay.addWidget(self.msg)
        go = QPushButton("SAVE")
        go.setAutoDefault(False)
        go.setMinimumHeight(36)
        go.setFont(hud_font(10, QFont.Weight.Bold))
        go.setStyleSheet(btn_css("primary", "center"))
        go.clicked.connect(self.save)
        lay.addWidget(go)

    def save(self) -> None:
        if self.new.text().strip() != self.again.text().strip():
            self.msg.setText("The two PINs are not the same.")
            return
        try:
            problem = inputlock.set_pin(self.new.text(), self.current.text())
        except Exception as e:
            problem = f"it could not be saved ({type(e).__name__})"
        if problem:
            self.msg.setText(f"Not saved: {problem}.")
            return
        self.accept()

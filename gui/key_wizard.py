"""gui/key_wizard.py — the API KEYS panel: one step per service, paste, check, save.

The key stays in a password field. It is never shown, logged or put into the HUD state that the TV
and the phone copy."""
from __future__ import annotations

import threading

from PyQt6.QtCore import Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QFont
from PyQt6.QtWidgets import QApplication, QHBoxLayout, QLabel, QLineEdit, QPushButton, QVBoxLayout

from core import key_wizard as wizard
from gui.overlays import _HudOverlay
from gui.style import btn_css, hud_font
from gui.theme import C


class KeyWizardOverlay(_HudOverlay):
    saved = pyqtSignal(str)                 # the service's title, never the key
    _checked = pyqtSignal(int, object)      # (number of the check, wizard.Result)
    _OW = 520

    def __init__(self, start: str = "", parent=None):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"""
            KeyWizardOverlay {{
                background: rgba(0, 6, 10, 249);
                border: 1px solid {C.BORDER_B};
                border-radius: 8px;
            }}
        """)
        self.setFixedWidth(self._OW)
        self._run = 0                       # raised to ignore a check that is no longer wanted
        self._pending = ""
        self._pending_new = False

        lay = QVBoxLayout(self)
        lay.setContentsMargins(22, 18, 22, 18)
        lay.setSpacing(10)
        self._title = self._label(12, C.PRI, bold=True)
        self._about = self._label(9, C.TEXT)
        self._have = self._label(8, C.TEXT_DIM)
        self._page_btn = self._button("1.  OTVORI STRANICU ZA KLJUČ", self._open_page)
        self._input = QLineEdit()
        self._input.setEchoMode(QLineEdit.EchoMode.Password)
        self._input.setPlaceholderText("2.  Nalepi ključ ovde (Ctrl+V)")
        self._input.setFont(hud_font(9))
        self._input.setFixedHeight(34)
        self._input.setStyleSheet(f"""
            QLineEdit {{ background: {C.PANEL2}; color: {C.TEXT};
                border: 1px solid {C.BORDER}; border-radius: 3px; padding: 4px 8px; }}
            QLineEdit:focus {{ border-color: {C.PRI}; }}
        """)
        self._input.textEdited.connect(lambda _: self._refresh_check_text())
        self._input.returnPressed.connect(self._check)
        self._check_btn = self._button("", self._check, "primary")
        self._note = self._label(9, C.TEXT_DIM)
        for w in (self._title, self._about, self._have, self._page_btn, self._input, self._check_btn, self._note):
            lay.addWidget(w)
        nav = QHBoxLayout()
        self._back_btn = self._button("NAZAD", lambda: self._go(self._at - 1))
        self._next_btn = self._button("DALJE", lambda: self._go(self._at + 1))
        for w in (self._back_btn, self._next_btn, self._button("ZATVORI", self._dismiss)):
            nav.addWidget(w)
        lay.addLayout(nav)

        self._checked.connect(self._on_checked)
        rungs = [s.rung for s in wizard.SERVICES]
        missing = wizard.missing()
        first = start if start in rungs else (missing[0] if missing else rungs[0])
        self._go(rungs.index(first))

    @staticmethod
    def _label(size: int, colour: str, bold: bool = False) -> QLabel:
        w = QLabel()
        w.setWordWrap(True)
        w.setTextFormat(Qt.TextFormat.PlainText)
        w.setFont(hud_font(size, QFont.Weight.Bold if bold else None))
        w.setStyleSheet(f"color: {colour}; background: transparent;")
        return w

    @staticmethod
    def _button(text: str, slot, kind: str = "dim") -> QPushButton:
        b = QPushButton(text)
        b.setFixedHeight(32)
        b.setFont(hud_font(8, QFont.Weight.Bold))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setStyleSheet(btn_css(kind))
        b.clicked.connect(lambda _=False: slot())
        return b

    def _go(self, index: int) -> None:
        self._forget()
        self._at = max(0, min(index, len(wizard.SERVICES) - 1))
        self._service = wizard.SERVICES[self._at]
        self._title.setText(f"API KLJUČEVI  ·  {self._at + 1}/{len(wizard.SERVICES)}  {self._service.title}")
        self._about.setText(self._service.about)
        self._back_btn.setEnabled(self._at > 0)
        self._next_btn.setEnabled(self._at < len(wizard.SERVICES) - 1)
        self._say("")
        self._refresh()

    def _refresh(self) -> None:
        self._has_key = bool(wizard.stored(self._service.rung))
        self._have.setText("Ključ je već sačuvan. Novi ga zamenjuje tek kad prođe proveru." if self._has_key
                           else "Ključ još nije podešen.")
        self._input.setEnabled(True)
        self._refresh_check_text()

    def _refresh_check_text(self) -> None:
        old = self._has_key and not self._input.text().strip()
        self._check_btn.setText("PROVERI SAČUVANI KLJUČ" if old else "3.  PROVERI I SAČUVAJ")
        self._check_btn.setEnabled(True)

    def _say(self, text: str, colour: str = "") -> None:
        self._note.setText(text)
        self._note.setStyleSheet(f"color: {colour or C.TEXT_DIM}; background: transparent;")
        self.adjustSize()

    def _open_page(self) -> None:
        QDesktopServices.openUrl(QUrl(self._service.page))

    def _check(self) -> None:
        if self._pending:
            return
        typed = self._input.text().strip()
        key = typed or wizard.stored(self._service.rung)
        bad = wizard.problem(self._service.rung, key)
        if bad:
            self._say(bad, C.RED)
            return
        self._run += 1
        self._pending, self._pending_new = key, bool(typed)
        self._input.setEnabled(False)
        self._check_btn.setEnabled(False)
        self._say(f"Proveravam kod servisa {self._service.title}…")
        threading.Thread(target=self._work, args=(self._run, self._service.rung, key), daemon=True).start()

    def _work(self, run: int, rung: str, key: str) -> None:
        try:
            result = wizard.check(rung, key)
        except Exception as exc:
            result = wizard.Result(False, f"Provera nije uspela ({type(exc).__name__}).")
        try:
            self._checked.emit(run, result)
        except RuntimeError:
            pass                            # the panel was closed meanwhile

    def _on_checked(self, run: int, result) -> None:
        if run != self._run:
            return
        key, new = self._pending, self._pending_new
        self._pending = ""
        text = result.text
        ok = result.ok
        if ok and new:
            try:
                wizard.save(self._service.rung, key)
            except Exception as exc:
                ok, text = False, f"Ključ radi, ali nije sačuvan ({type(exc).__name__}). Pokušaj ponovo."
            else:
                self._clear_clipboard(key)
                self._input.clear()
                text = f"Sačuvano. {text}"
                self.saved.emit(self._service.title)
        self._refresh()
        self._say(text, C.GREEN if ok else C.RED)

    @staticmethod
    def _clear_clipboard(key: str) -> None:
        board = QApplication.clipboard()
        if board.text().strip() == key:
            board.clear()

    def _forget(self) -> None:
        self._run += 1
        self._pending = ""
        self._input.clear()

    def _dismiss(self) -> None:
        self._forget()
        self.hide()
        self.deleteLater()

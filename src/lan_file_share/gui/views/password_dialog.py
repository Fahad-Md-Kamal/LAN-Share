from __future__ import annotations

from PySide6.QtWidgets import QDialog, QLineEdit, QPushButton, QVBoxLayout, QWidget

from ...core.config import MIN_CHAT_PASSWORD_LENGTH
from ..widgets.helpers import make_label


class PasswordDialog(QDialog):
    """Asks for a new password twice; empty means no password.
    `password()` is valid once the dialog is accepted."""

    def __init__(self, parent: QWidget | None, title: str, intro: str, accept_text: str):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 24)
        layout.setSpacing(8)
        intro_label = make_label(intro, "hint")
        intro_label.setWordWrap(True)
        layout.addWidget(intro_label)
        layout.addSpacing(6)

        layout.addWidget(make_label("PASSWORD", "section"))
        self._first = self._password_field()
        layout.addWidget(self._first)
        layout.addWidget(make_label("CONFIRM PASSWORD", "section"))
        self._second = self._password_field()
        layout.addWidget(self._second)

        self._error = make_label("", "hint")
        layout.addWidget(self._error)

        self._ok = QPushButton(accept_text)
        self._ok.setObjectName("primary")
        self._ok.setDefault(True)
        self._ok.clicked.connect(self._submit)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("ghost")
        cancel.clicked.connect(self.reject)
        layout.addWidget(self._ok)
        layout.addWidget(cancel)

    def _password_field(self) -> QLineEdit:
        field = QLineEdit()
        field.setEchoMode(QLineEdit.Password)
        field.returnPressed.connect(self._submit)
        return field

    def password(self) -> str | None:
        return self._first.text() or None

    def _submit(self) -> None:
        if 0 < len(self._first.text()) < MIN_CHAT_PASSWORD_LENGTH:
            self._error.setText(f"Use at least {MIN_CHAT_PASSWORD_LENGTH} characters, or leave both empty.")
        elif self._first.text() != self._second.text():
            self._error.setText("The two passwords don't match.")
        else:
            self.accept()

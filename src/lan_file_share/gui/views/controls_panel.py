from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLineEdit,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
)

from ...core import ShareConfig
from ...core.config import DEFAULT_CHAT_MAX_UPLOAD, default_chat_dir
from .. import theme
from ..settings import Preferences
from ..widgets.helpers import make_card, make_label, repolish
from ..widgets.toggle import Toggle


class ControlsPanel(QFrame):
    """Left card: what to share and how. Emits intents; owns no server logic."""

    toggle_requested = Signal()
    network_changed = Signal()
    password_requested = Signal()

    def __init__(self, ips: list[str], prefs: Preferences, firewall_available: bool = False):
        super().__init__()
        self._firewall_available = firewall_available
        make_card(self)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 24)
        layout.setSpacing(8)

        self._share_folder = Toggle("Also share a folder from this PC")
        self._share_folder.setChecked(prefs.share_folder)
        layout.addWidget(self._share_folder)
        layout.addWidget(make_label("Off: people only get files that are sent in a chat.", "hint"))
        row = QHBoxLayout()
        self._folder = QLineEdit(prefs.folder)
        self._folder.setReadOnly(True)
        self._browse = QPushButton("Browse")
        self._browse.setObjectName("ghost")
        self._browse.setCursor(Qt.PointingHandCursor)
        self._browse.clicked.connect(self._pick_folder)
        row.addWidget(self._folder, 1)
        row.addWidget(self._browse)
        layout.addLayout(row)
        layout.addSpacing(10)

        layout.addWidget(make_label("NETWORK", "section"))
        self._ip = QComboBox()
        self._ip.addItems(ips)
        self._ip.currentIndexChanged.connect(lambda _: self.network_changed.emit())
        layout.addWidget(self._ip)
        layout.addSpacing(10)

        layout.addWidget(make_label("PORT", "section"))
        self._port = QSpinBox()
        self._port.setRange(1024, 65535)
        self._port.setValue(prefs.port)
        layout.addWidget(self._port)
        layout.addSpacing(14)

        self._upload = Toggle("Let people upload into that folder")
        self._upload.setChecked(prefs.allow_upload)
        layout.addWidget(self._upload)

        self._firewall = Toggle("Open firewall port while running")
        self._firewall.setChecked(prefs.open_firewall and firewall_available)
        if firewall_available:
            layout.addSpacing(10)
            layout.addWidget(self._firewall)
            layout.addWidget(make_label("Uses ufw; asks for your password, and closes the port when you stop.", "hint"))
        else:
            self._firewall.hide()

        layout.addStretch(1)

        self._password = QPushButton("Change password")
        self._password.setObjectName("ghost")
        self._password.setCursor(Qt.PointingHandCursor)
        self._password.clicked.connect(self.password_requested)
        layout.addWidget(self._password)
        layout.addSpacing(4)

        self._button = QPushButton("Start messenger")
        self._button.setObjectName("primary")
        self._button.setCursor(Qt.PointingHandCursor)
        self._button.clicked.connect(self.toggle_requested)
        self._glow = QGraphicsDropShadowEffect(self._button)
        self._glow.setBlurRadius(36)
        self._glow.setOffset(0, 8)
        self._button.setGraphicsEffect(self._glow)
        layout.addWidget(self._button)
        self._running = False
        self._share_folder.toggled.connect(lambda _: self._update_enabled())
        self.set_running(False)

    # ---- values ----
    def folder(self) -> str:
        return self._folder.text()

    def set_folder(self, path: str) -> None:
        self._folder.setText(path)

    def share_folder(self, path: str) -> None:
        """Choose a folder and switch folder sharing on."""
        self.set_folder(path)
        self._share_folder.setChecked(True)

    def selected_ip(self) -> str:
        return self._ip.currentText()

    def preferences(self) -> Preferences:
        return Preferences(
            folder=self.folder(),
            port=self._port.value(),
            allow_upload=self._upload.isChecked(),
            open_firewall=self._firewall.isChecked(),
            share_folder=self._share_folder.isChecked(),
        )

    def build_config(self, password: str | None) -> ShareConfig:
        """Raises ConfigError if the current choices are invalid."""
        return ShareConfig(
            root=Path(self.folder()) if self._share_folder.isChecked() else None,
            port=self._port.value(),
            allow_upload=self._share_folder.isChecked() and self._upload.isChecked(),
            open_firewall=self._firewall_available and self._firewall.isChecked(),
            max_upload_bytes=DEFAULT_CHAT_MAX_UPLOAD,
            password=password,
            require_invite=False,  # one address and QR code for everybody
            chat_dir=default_chat_dir(),
        )

    # ---- state ----
    def set_running(self, running: bool) -> None:
        self._running = running
        self._update_enabled()
        self._button.setText("Stop messenger" if running else "Start messenger")
        self._button.setProperty("running", running)
        repolish(self._button)
        glow = QColor(theme.RED if running else theme.ACCENT_A)
        glow.setAlpha(120)
        self._glow.setColor(glow)

    def _update_enabled(self) -> None:
        for widget in (self._share_folder, self._port, self._firewall):
            widget.setEnabled(not self._running)
        for widget in (self._folder, self._browse, self._upload):
            widget.setEnabled(not self._running and self._share_folder.isChecked())

    def _pick_folder(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose a folder to share", self.folder())
        if path:
            self.set_folder(path)

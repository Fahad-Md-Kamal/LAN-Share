from __future__ import annotations

from PySide6.QtCore import QTimer, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import QFrame, QGraphicsDropShadowEffect, QHBoxLayout, QPushButton, QVBoxLayout

from ...core import SessionStats
from .. import theme
from ..qr import qr_pixmap
from ..widgets.activity_log import ActivityLog
from ..widgets.helpers import make_card, make_label, repolish
from ..widgets.pulse_dot import PulseDot
from ..widgets.qr_canvas import QrCanvas
from ..widgets.stat_tile import StatTile

_QR_SIZE = 208


class SharePanel(QFrame):
    """Right card: QR code, address, live counters and the activity log. Purely presentational."""

    def __init__(self):
        super().__init__()
        make_card(self)
        self._url: str | None = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(26, 24, 26, 24)
        layout.setSpacing(8)

        top = QHBoxLayout()
        top.addWidget(make_label("SCAN WITH YOUR PHONE", "section"))
        top.addStretch(1)
        self._dot = PulseDot()
        self._pill = make_label("Stopped", "pill")
        top.addWidget(self._dot)
        top.addWidget(self._pill)
        layout.addLayout(top)
        layout.addSpacing(6)

        mid = QHBoxLayout()
        mid.setSpacing(22)
        self._qr = QrCanvas()
        self._qr_glow = QGraphicsDropShadowEffect(self._qr)
        self._qr_glow.setBlurRadius(60)
        self._qr_glow.setOffset(0, 0)
        self._qr.setGraphicsEffect(self._qr_glow)
        mid.addWidget(self._qr)
        mid.addLayout(self._build_info(), 1)
        layout.addLayout(mid)

        layout.addSpacing(10)
        tiles = QHBoxLayout()
        tiles.setSpacing(12)
        self._devices = StatTile("Devices")
        self._requests = StatTile("Requests")
        self._received = StatTile("Files received")
        for tile in (self._devices, self._requests, self._received):
            tiles.addWidget(tile, 1)
        layout.addLayout(tiles)

        layout.addSpacing(10)
        layout.addWidget(make_label("ACTIVITY", "section"))
        self._log = ActivityLog()
        layout.addWidget(self._log, 1)

        self.set_live(None)

    def _build_info(self) -> QVBoxLayout:
        info = QVBoxLayout()
        info.setSpacing(8)
        info.addStretch(1)
        info.addWidget(make_label("ADDRESS", "section"))
        self._url_label = make_label("—", "url")
        self._url_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._url_label.setWordWrap(True)
        info.addWidget(self._url_label)

        buttons = QHBoxLayout()
        self._copy = QPushButton("Copy")
        self._open = QPushButton("Open")
        for button in (self._copy, self._open):
            button.setObjectName("ghost")
            button.setCursor(Qt.PointingHandCursor)
            buttons.addWidget(button)
        self._copy.clicked.connect(self._copy_url)
        self._open.clicked.connect(self._open_url)
        buttons.addStretch(1)
        info.addLayout(buttons)
        info.addSpacing(6)
        info.addWidget(
            make_label("Phone and PC must be on the same WiFi.\nIf it won't load, try your phone's hotspot.", "hint")
        )
        info.addStretch(1)
        return info

    # ---- public API ----
    def set_live(self, url: str | None) -> None:
        """Show the address and QR for `url`, or the stopped state when it is None."""
        live = url is not None
        self._url = url
        self._dot.set_active(live)
        self._pill.setText("Live" if live else "Stopped")
        self._pill.setProperty("live", live)
        repolish(self._pill)
        self._copy.setEnabled(live)
        self._open.setEnabled(live)

        glow = QColor(theme.ACCENT_A)
        glow.setAlpha(170 if live else 0)
        self._qr_glow.setColor(glow)

        if url is not None:
            fresh = not self._qr.has_pixmap()
            self._url_label.setText(url)
            self._qr.set_pixmap(qr_pixmap(url, _QR_SIZE), animate=fresh)
        else:
            self._url_label.setText("—")
            self._qr.set_pixmap(None)

    def set_stats(self, stats: SessionStats) -> None:
        self._devices.set_value(stats.devices)
        self._requests.set_value(stats.requests)
        self._received.set_value(stats.files_received)

    def add_activity(self, kind: str, text: str) -> None:
        self._log.add(kind, text)

    # ---- actions ----
    def _copy_url(self) -> None:
        if self._url:
            QGuiApplication.clipboard().setText(self._url)
            self._copy.setText("Copied ✓")
            QTimer.singleShot(1400, lambda: self._copy.setText("Copy"))

    def _open_url(self) -> None:
        if self._url:
            QDesktopServices.openUrl(QUrl(self._url))

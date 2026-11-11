from __future__ import annotations

from typing import Literal
from urllib.parse import urlsplit

from PySide6.QtCore import QTimer, Qt, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QPushButton,
    QVBoxLayout,
)

from ...core import SessionStats
from .. import theme
from ..qr import qr_pixmap
from ..widgets.activity_log import ActivityLog
from ..widgets.helpers import make_card, make_label, repolish
from ..widgets.pulse_dot import PulseDot
from ..widgets.qr_canvas import QrCanvas
from ..widgets.stat_tile import StatTile
from ..widgets.toggle import Toggle

_QR_SIZE = 208

RemoteState = Literal["unavailable", "idle", "off", "starting", "on"]

_REMOTE_HINTS: dict[str, str] = {
    "unavailable": "Install ngrok to enable internet access.",
    "idle": "Start sharing to enable internet access.",
    "off": "Local WiFi only. Phone and PC must be on the same network.",
    "starting": "Starting ngrok…",
    "on": "Public link is live. Visitors need the QR code and your password.",
}


class SharePanel(QFrame):
    """Right card: QR code, addresses, internet switch, live counters and the activity log.
    Purely presentational: it emits intents and renders whatever it is told."""

    remote_toggled = Signal(bool)  # user flipped the internet switch

    def __init__(self):
        super().__init__()
        make_card(self)
        self._local: str | None = None
        self._public: str | None = None
        self._target: Literal["local", "internet"] = "local"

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

        self.set_live(None, None)
        self.set_remote_state("idle")

    def _build_info(self) -> QVBoxLayout:
        info = QVBoxLayout()
        info.setSpacing(8)
        info.addStretch(1)

        heading = QHBoxLayout()
        heading.addWidget(make_label("ADDRESS", "section"))
        heading.addStretch(1)
        self._seg_local = self._segment("Local", "local")
        self._seg_internet = self._segment("Internet", "internet")
        group = QButtonGroup(self)
        group.setExclusive(True)
        for button in (self._seg_local, self._seg_internet):
            group.addButton(button)
            heading.addWidget(button)
        info.addLayout(heading)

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

        info.addSpacing(8)
        self._remote = Toggle("Share over the internet")
        self._remote.clicked.connect(self.remote_toggled)
        info.addWidget(self._remote)
        self._remote_hint = make_label("", "hint")
        self._remote_hint.setWordWrap(True)
        info.addWidget(self._remote_hint)
        info.addStretch(1)
        return info

    def _segment(self, text: str, target: Literal["local", "internet"]) -> QPushButton:
        button = QPushButton(text)
        button.setObjectName("seg")
        button.setCheckable(True)
        button.setCursor(Qt.PointingHandCursor)
        button.clicked.connect(lambda: self._select(target))
        return button

    # ---- public API ----
    def set_live(self, local: str | None, public: str | None) -> None:
        """Show the share links (with any access code already included), or the stopped state."""
        live = local is not None
        newly_public = public is not None and self._public is None
        self._local, self._public = local, public

        self._dot.set_active(live)
        self._pill.setText("Live" if live else "Stopped")
        self._pill.setProperty("live", live)
        repolish(self._pill)

        self._seg_local.setEnabled(live)
        self._seg_internet.setEnabled(public is not None)
        if public is None:
            self._target = "local"
        elif newly_public:
            self._target = "internet"  # someone off the WiFi needs this one
        self._seg_local.setChecked(self._target == "local")
        self._seg_internet.setChecked(self._target == "internet")
        self._render(animate=newly_public)

    def set_remote_state(self, state: RemoteState) -> None:
        self._remote.setEnabled(state in ("off", "on"))
        self._remote.setChecked(state in ("starting", "on"))
        self._remote_hint.setText(_REMOTE_HINTS[state])

    def set_stats(self, stats: SessionStats) -> None:
        self._devices.set_value(stats.devices)
        self._requests.set_value(stats.requests)
        self._received.set_value(stats.files_received)

    def add_activity(self, kind: str, text: str) -> None:
        self._log.add(kind, text)

    # ---- rendering ----
    def _active_url(self) -> str | None:
        return self._public if self._target == "internet" else self._local

    def _select(self, target: Literal["local", "internet"]) -> None:
        self._target = target
        self._render(animate=True)

    def _render(self, animate: bool) -> None:
        url = self._active_url()
        glow = QColor(theme.ACCENT_A)
        glow.setAlpha(170 if url else 0)
        self._qr_glow.setColor(glow)
        self._copy.setEnabled(url is not None)
        self._open.setEnabled(url is not None)

        if url is None:
            self._url_label.setText("—")
            self._qr.set_pixmap(None)
            return
        # Show a clean address; the one-time invite stays in the QR code and the copied link.
        parts = urlsplit(url)
        self._url_label.setText(f"{parts.scheme}://{parts.netloc}")
        fresh = animate or not self._qr.has_pixmap()
        self._qr.set_pixmap(qr_pixmap(url, _QR_SIZE), animate=fresh)

    # ---- actions ----
    def _copy_url(self) -> None:
        url = self._active_url()
        if url:
            QGuiApplication.clipboard().setText(url)
            self._copy.setText("Copied ✓")
            QTimer.singleShot(1400, lambda: self._copy.setText("Copy"))

    def _open_url(self) -> None:
        url = self._active_url()
        if url:
            QDesktopServices.openUrl(QUrl(url))

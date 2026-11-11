from __future__ import annotations

import dataclasses
from pathlib import Path

from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QPainter, QRadialGradient
from PySide6.QtWidgets import QDialog, QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from ...core import DeviceConnected, Event, PasswordChanged, ShareError, TunnelStatus, UfwFirewall
from ...core.network import build_url, discover_ips, with_invite
from .. import theme
from ..controller import ShareController
from ..formatting import describe
from ..settings import AppSettings
from ..widgets.branding import GradientText, Logo
from ..widgets.helpers import make_label
from .controls_panel import ControlsPanel
from .password_dialog import PasswordDialog
from .share_panel import SharePanel


class MainWindow(QWidget):
    """Composes the panels and wires them to the controller. Contains no sharing logic."""

    def __init__(
        self,
        password: str,
        controller: ShareController | None = None,
        settings: AppSettings | None = None,
    ):
        super().__init__()
        self._password = password  # kept in memory only, never saved
        self.setWindowTitle("LAN Share")
        self.resize(1060, 760)
        self.setMinimumSize(940, 700)
        self.setAcceptDrops(True)

        self._controller = controller or ShareController()
        self._settings = settings or AppSettings()

        self._controls = ControlsPanel(discover_ips(), self._settings.load(), UfwFirewall.available())
        self._share = SharePanel()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(32, 28, 32, 28)
        outer.setSpacing(22)
        outer.addLayout(self._build_header())
        body = QHBoxLayout()
        body.setSpacing(22)
        body.addWidget(self._controls, 5)
        body.addWidget(self._share, 6)
        outer.addLayout(body, 1)

        self._share.set_remote_state(self._remote_state())
        self._controls.toggle_requested.connect(self._toggle)
        self._controls.network_changed.connect(self._refresh_link)
        self._controls.password_requested.connect(self._change_password)
        self._share.remote_toggled.connect(self._on_remote_toggled)
        self._controller.event.connect(self._on_event)
        self._controller.state_changed.connect(self._on_state_changed)
        self._controller.stats_changed.connect(lambda: self._share.set_stats(self._controller.stats))

    def _build_header(self) -> QHBoxLayout:
        header = QHBoxLayout()
        header.setSpacing(16)
        header.addWidget(Logo())
        titles = QVBoxLayout()
        titles.setSpacing(0)
        titles.addWidget(GradientText("LAN Share"))
        titles.addWidget(
            make_label("Send files between this PC and your phone over WiFi — no app needed.", "subtitle")
        )
        header.addLayout(titles)
        header.addStretch(1)
        return header

    # ---- controller wiring ----
    def _toggle(self) -> None:
        if self._controller.running:
            self._controller.stop()
            return
        try:
            config = dataclasses.replace(self._controls.build_config(), password=self._password)
            self._controller.start(config)
        except ShareError as e:
            self._share.add_activity("error", str(e))
            return
        self._settings.save(self._controls.preferences())

    def _change_password(self) -> None:
        running = self._controller.running
        intro = (
            "Choose a new password. Every connected phone is logged out and the QR code changes."
            if running
            else "Choose the password phones must enter after scanning the QR code."
        )
        dialog = PasswordDialog(self, "Change password", intro, "Save password")
        if dialog.exec() != QDialog.Accepted:
            return
        self._password = dialog.password()
        if running:
            try:
                self._controller.set_password(self._password)
            except ShareError as e:
                self._share.add_activity("error", str(e))

    def _on_state_changed(self, running: bool) -> None:
        self._controls.set_running(running)
        self._refresh_link()
        self._share.set_remote_state(self._remote_state())

    def _remote_state(self) -> str:
        if not self._controller.remote_available:
            return "unavailable"
        if not self._controller.running:
            return "idle"
        return "on" if self._controller.public_url else "off"

    def _on_remote_toggled(self, enabled: bool) -> None:
        if enabled and not self._confirm_public():
            self._share.set_remote_state(self._remote_state())  # put the switch back
            return
        self._controller.set_remote(enabled)
        if enabled:
            self._share.set_remote_state("starting")

    def _confirm_public(self) -> bool:
        config = self._controller.config
        text = (
            "This makes the shared folder reachable from the internet through ngrok.\n\n"
            "Visitors need the one-time QR code and your password. Each QR code works for one "
            "device only, and a new one appears after every connection."
        )
        if config is not None and config.allow_upload:
            text += "\n\nUploads are enabled, so they could also write files into this folder."
        answer = QMessageBox.warning(
            self,
            "Share over the internet?",
            text,
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        return answer == QMessageBox.Yes

    def _refresh_link(self) -> None:
        config = self._controller.config
        if not (self._controller.running and config is not None):
            self._share.set_live(None, None)
            return
        invite = self._controller.invite_token
        public = self._controller.public_url
        local = with_invite(build_url(self._controls.selected_ip(), config.port), invite)
        self._share.set_live(local, with_invite(public, invite) if public else None)

    def _on_tunnel_status(self, event: TunnelStatus) -> None:
        if event.kind == "starting":
            self._share.set_remote_state("starting")
            return
        self._refresh_link()
        self._share.set_remote_state(self._remote_state())

    def _on_event(self, event: Event) -> None:
        if isinstance(event, TunnelStatus):
            self._on_tunnel_status(event)
        elif isinstance(event, (DeviceConnected, PasswordChanged)):
            self._refresh_link()  # the QR code was used up or the password changed: show the new one
        entry = describe(event)
        if entry is not None:
            self._share.add_activity(*entry)

    # ---- window behaviour ----
    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.BG))
        w, h = self.width(), self.height()
        glows = ((w * 0.05, -h * 0.05, theme.ACCENT_A, 95), (w * 0.98, h * 1.0, theme.ACCENT_B, 60))
        for cx, cy, color, alpha in glows:
            gradient = QRadialGradient(QPointF(cx, cy), max(w, h) * 0.65)
            c = QColor(color)
            c.setAlpha(alpha)
            gradient.setColorAt(0, c)
            c.setAlpha(0)
            gradient.setColorAt(1, c)
            p.fillRect(self.rect(), gradient)

    def dragEnterEvent(self, event):
        if not self._controller.running and event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event):
        for url in event.mimeData().urls():
            path = Path(url.toLocalFile())
            if path.is_file():
                path = path.parent
            if path.is_dir():
                self._controls.set_folder(str(path))
                break

    def closeEvent(self, event):
        self._controller.stop()
        super().closeEvent(event)

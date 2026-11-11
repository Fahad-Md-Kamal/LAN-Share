from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QPainter, QRadialGradient
from PySide6.QtWidgets import QHBoxLayout, QMessageBox, QVBoxLayout, QWidget

from ...core import Event, ShareError, TunnelStatus, UfwFirewall
from ...core.network import build_url, discover_ips, with_token
from .. import theme
from ..controller import ShareController
from ..formatting import describe
from ..settings import AppSettings
from ..widgets.branding import GradientText, Logo
from ..widgets.helpers import make_label
from .controls_panel import ControlsPanel
from .share_panel import SharePanel


class MainWindow(QWidget):
    """Composes the panels and wires them to the controller. Contains no sharing logic."""

    def __init__(self, controller: ShareController | None = None, settings: AppSettings | None = None):
        super().__init__()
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
            self._controller.start(self._controls.build_config())
        except ShareError as e:
            self._share.add_activity("error", str(e))
            return
        self._settings.save(self._controls.preferences())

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
            "Only people who have the link with its access code can open it, and the code "
            "changes every time you turn this on. Local devices will need the new QR code too."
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
        token = self._controller.access_token
        public = self._controller.public_url
        local = with_token(build_url(self._controls.selected_ip(), config.port), token)
        self._share.set_live(local, with_token(public, token) if public else None)

    def _on_tunnel_status(self, event: TunnelStatus) -> None:
        if event.kind == "starting":
            self._share.set_remote_state("starting")
            return
        self._refresh_link()
        self._share.set_remote_state(self._remote_state())

    def _on_event(self, event: Event) -> None:
        if isinstance(event, TunnelStatus):
            self._on_tunnel_status(event)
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

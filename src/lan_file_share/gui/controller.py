"""Qt adapter around the core server.

The server publishes events on its HTTP worker threads; this controller hops
them onto the GUI thread via a queued signal so widgets are only touched
from the thread that owns them.
"""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal

from ..core import (
    Event,
    FileReceived,
    RequestServed,
    SessionStats,
    ShareConfig,
    ShareServer,
    UfwFirewall,
)


class ShareController(QObject):
    event = Signal(object)  # a core Event, delivered on the GUI thread
    state_changed = Signal(bool)  # running?
    stats_changed = Signal()

    _incoming = Signal(object)  # worker thread -> GUI thread hop

    def __init__(self, server: ShareServer | None = None) -> None:
        super().__init__()
        # pkexec shows a graphical password prompt, so no terminal is needed.
        firewall = UfwFirewall(elevate="pkexec") if UfwFirewall.available() else None
        self._server = server or ShareServer(firewall=firewall)
        self.stats = SessionStats()
        self._server.bus.subscribe(self._incoming.emit)
        self._incoming.connect(self._dispatch)

    @property
    def running(self) -> bool:
        return self._server.running

    @property
    def config(self) -> ShareConfig | None:
        return self._server.config

    def start(self, config: ShareConfig) -> None:
        """Raises ShareError subclasses on failure; the caller shows them."""
        self.stats.reset()
        self._server.start(config)
        self.stats_changed.emit()
        self.state_changed.emit(True)

    def stop(self) -> None:
        if self._server.running:
            self._server.stop()
            self.state_changed.emit(False)

    def _dispatch(self, event: Event) -> None:
        self.stats.record(event)
        self.event.emit(event)
        if isinstance(event, (RequestServed, FileReceived)):
            self.stats_changed.emit()

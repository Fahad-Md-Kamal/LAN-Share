from __future__ import annotations

import sys
import threading
from http.server import ThreadingHTTPServer

from .config import ShareConfig
from .errors import ServerStartError
from .events import EventBus, FirewallStatus, ServerStarted, ServerStopped
from .firewall import Firewall, FirewallError
from .handler import make_handler


class _HTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def handle_error(self, request, client_address) -> None:
        # Phones routinely cancel transfers mid-flight; that's not worth a traceback.
        if isinstance(sys.exc_info()[1], (BrokenPipeError, ConnectionResetError)):
            return
        super().handle_error(request, client_address)


class ShareServer:
    """Owns the HTTP server and its thread. Reports activity through `bus`."""

    def __init__(self, bus: EventBus | None = None, firewall: Firewall | None = None) -> None:
        self.bus = bus or EventBus()
        self._firewall = firewall
        self._opened_port: int | None = None  # set only if *we* added the firewall rule
        self._httpd: _HTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._config: ShareConfig | None = None

    @property
    def running(self) -> bool:
        return self._httpd is not None

    @property
    def config(self) -> ShareConfig | None:
        return self._config

    @property
    def port(self) -> int | None:
        """The bound port (differs from the config when it asked for port 0)."""
        return self._httpd.server_address[1] if self._httpd else None

    def start(self, config: ShareConfig) -> None:
        if self.running:
            raise ServerStartError("Server is already running")
        try:
            httpd = _HTTPServer((config.host, config.port), make_handler(config, self.bus))
        except OSError as e:
            raise ServerStartError(f"Cannot listen on port {config.port}: {e.strerror or e}") from e

        self._httpd, self._config = httpd, config
        self._thread = threading.Thread(
            target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, name="lan-share-http", daemon=True
        )
        self._thread.start()
        self.bus.publish(ServerStarted(config))
        if config.open_firewall:
            self._open_firewall(httpd.server_address[1])

    def stop(self) -> None:
        if self._httpd is None:
            return
        httpd, thread = self._httpd, self._thread
        self._httpd = self._thread = self._config = None
        httpd.shutdown()
        httpd.server_close()
        if thread is not None:
            thread.join(timeout=2)
        self._close_firewall()
        self.bus.publish(ServerStopped())

    def _open_firewall(self, port: int) -> None:
        """A firewall problem never stops sharing; it is reported and the user can fix it."""
        if self._firewall is None:
            self.bus.publish(FirewallStatus("skipped", port, "no supported firewall (ufw) found"))
            return
        try:
            outcome = self._firewall.open_port(port)
        except FirewallError as e:
            self.bus.publish(FirewallStatus("failed", port, str(e)))
            return
        match outcome:
            case "added":
                self._opened_port = port
                self.bus.publish(FirewallStatus("opened", port))
            case "existing":
                self.bus.publish(FirewallStatus("skipped", port, "already allowed; leaving your rule untouched"))
            case "inactive":
                self.bus.publish(FirewallStatus("skipped", port, "firewall is not enabled; nothing to open"))

    def _close_firewall(self) -> None:
        port, self._opened_port = self._opened_port, None
        if port is None or self._firewall is None:
            return
        try:
            self._firewall.close_port(port)
        except FirewallError as e:
            self.bus.publish(FirewallStatus("failed", port, f"could not close port {port}: {e}"))
        else:
            self.bus.publish(FirewallStatus("closed", port))

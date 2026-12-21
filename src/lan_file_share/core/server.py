from __future__ import annotations

import sys
import threading
from http.server import ThreadingHTTPServer

from .access import AccessGate
from .config import ShareConfig, validate_password
from .errors import ServerStartError
from .events import EventBus, FirewallStatus, PasswordChanged, ServerStarted, ServerStopped, TunnelStatus
from .firewall import Firewall, FirewallError
from .handler import make_handler
from .tunnel import Tunnel, TunnelError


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

    def __init__(
        self,
        bus: EventBus | None = None,
        firewall: Firewall | None = None,
        tunnel: Tunnel | None = None,
    ) -> None:
        self.bus = bus or EventBus()
        self.gate = AccessGate()
        self._firewall = firewall
        self._tunnel = tunnel
        self._tunnel_lock = threading.Lock()
        self._public_url: str | None = None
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
    def tunnel_available(self) -> bool:
        return self._tunnel is not None

    @property
    def public_url(self) -> str | None:
        """The internet-facing base URL while the tunnel is up, else None."""
        return self._public_url

    @property
    def invite_token(self) -> str | None:
        """The current single-use invite (the code inside the QR link), or None without a password."""
        return self.gate.invite

    @property
    def password_protected(self) -> bool:
        return self.gate.active

    def set_password(self, password: str) -> None:
        """Change the password while running. Logs every device out and issues a new invite.
        Raises ConfigError if the password is too short."""
        validate_password(password)
        self.gate.set_password(password)
        self.bus.publish(PasswordChanged())

    @property
    def port(self) -> int | None:
        """The bound port (differs from the config when it asked for port 0)."""
        return self._httpd.server_address[1] if self._httpd else None

    def start(self, config: ShareConfig) -> None:
        if self.running:
            raise ServerStartError("Server is already running")
        try:
            httpd = _HTTPServer((config.host, config.port), make_handler(config, self.bus, self.gate))
        except OSError as e:
            raise ServerStartError(f"Cannot listen on port {config.port}: {e.strerror or e}") from e

        if config.password is not None:
            self.gate.set_password(config.password, config.require_invite)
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
        self.stop_tunnel()  # cut off internet access before anything else
        httpd, thread = self._httpd, self._thread
        self._httpd = self._thread = self._config = None
        httpd.shutdown()
        httpd.server_close()
        if thread is not None:
            thread.join(timeout=2)
        self._close_firewall()
        self.gate.clear()
        self.bus.publish(ServerStopped())

    def start_tunnel(self) -> None:
        """Expose the running share to the internet. Blocks until ngrok is up (or fails);
        the outcome is reported as TunnelStatus events, so call it off the UI thread."""
        with self._tunnel_lock:
            if self._public_url is not None:
                return
            port = self.port
            if self._tunnel is None or port is None:
                reason = "ngrok is not installed" if self._tunnel is None else "start sharing first"
                self.bus.publish(TunnelStatus("failed", detail=reason))
                return
            if not self.gate.active:
                # Never put an unprotected folder on the internet.
                self.bus.publish(TunnelStatus("failed", detail="set a password before sharing over the internet"))
                return
            self.bus.publish(TunnelStatus("starting"))
            try:
                url = self._tunnel.start(port)
            except TunnelError as e:
                self.bus.publish(TunnelStatus("failed", detail=str(e)))
                return
            self._public_url = url
            self.bus.publish(TunnelStatus("started", url=url))

    def stop_tunnel(self) -> None:
        with self._tunnel_lock:
            if self._public_url is None:
                return
            self._public_url = None
            if self._tunnel is not None:
                self._tunnel.stop()
            self.bus.publish(TunnelStatus("stopped"))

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

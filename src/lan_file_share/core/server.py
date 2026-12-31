from __future__ import annotations

import re
import socket
import sqlite3
import ssl
import sys
import threading
from collections import Counter
from http.server import ThreadingHTTPServer

from .access import AccessGate
from .chat import ChatRoutes, ChatService
from .config import ShareConfig, validate_password
from .errors import ConfigError, ServerStartError
from .events import EventBus, FirewallStatus, PasswordChanged, ServerStarted, ServerStopped, TunnelStatus
from .firewall import Firewall, FirewallError
from .handler import make_handler
from .network import discover_ips, is_local_client
from .tls import Identity, load_identity
from .tunnel import Tunnel, TunnelError


_MAX_CONNECTIONS = 256
_MAX_PER_CLIENT = 40
_HANDSHAKE_TIMEOUT_SECONDS = 10.0


class _HTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, address, handler, tls: ssl.SSLContext | None = None) -> None:
        self._tls = tls
        self._count_lock = threading.Lock()
        self._open: Counter[str] = Counter()  # client address -> open connections
        super().__init__(address, handler)

    def verify_request(self, request, client_address) -> bool:
        """Only this PC and private-network addresses may connect, even if the router forwards the port."""
        return is_local_client(client_address[0])

    def process_request(self, request, client_address) -> None:
        client = client_address[0]
        with self._count_lock:
            # Tunnel visitors all arrive from this PC, so only the total limits them.
            crowded = self._open[client] >= _MAX_PER_CLIENT and client != "127.0.0.1"
            if crowded or self._open.total() >= _MAX_CONNECTIONS:
                refused = True
            else:
                refused = False
                self._open[client] += 1
        if refused:
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._release(client)
            raise

    def _release(self, client: str) -> None:
        with self._count_lock:
            self._open[client] -= 1
            if self._open[client] <= 0:
                del self._open[client]

    def process_request_thread(self, request, client_address) -> None:
        try:
            if self._tls is not None:
                # On this worker thread, so a stalled handshake can't hold up anyone else.
                try:
                    request.settimeout(_HANDSHAKE_TIMEOUT_SECONDS)
                    if request.recv(1, socket.MSG_PEEK) not in (b"\x16", b""):
                        _redirect_to_https(request)
                        self.shutdown_request(request)
                        return
                    request = self._tls.wrap_socket(request, server_side=True)
                except OSError:  # includes ssl.SSLError and timeouts
                    self.shutdown_request(request)
                    return
            super().process_request_thread(request, client_address)
        finally:
            self._release(client_address[0])

    def handle_error(self, request, client_address) -> None:
        # Phones routinely cancel transfers mid-flight; that's not worth a traceback.
        if isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, ssl.SSLError)):
            return
        super().handle_error(request, client_address)


def _redirect_to_https(request: socket.socket) -> None:
    """Someone typed the address without https://. Send the browser to the encrypted address."""
    head = request.recv(8192).decode("latin-1")
    host = re.search(r"\r\nHost:[ \t]*([0-9A-Za-z.\-]+(?::[0-9]{1,5})?)[ \t]*\r\n", head, re.IGNORECASE)
    if host:
        request.sendall(
            f"HTTP/1.0 307 Temporary Redirect\r\nLocation: https://{host[1]}/\r\n"
            "Content-Length: 0\r\nConnection: close\r\n\r\n".encode()
        )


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
        self._chat: ChatService | None = None
        self._identity: Identity | None = None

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
    def fingerprint(self) -> str | None:
        """SHA-256 fingerprint of the HTTPS certificate while the messenger runs, else None."""
        return self._identity.fingerprint if self._identity else None

    @property
    def password_protected(self) -> bool:
        return self.gate.active

    def set_password(self, password: str | None) -> None:
        """Change the password while running and log every device out. None removes it, so anyone
        on the network can get in. Raises ConfigError if that isn't possible."""
        config = self._config
        if password is None:
            if self._public_url is not None:
                raise ConfigError("Turn off internet access before removing the password")
            self.gate.clear()
        elif config is None:
            validate_password(password)
            self.gate.set_password(password)
        else:
            validate_password(password, config.min_password_length)
            self.gate.set_password(password, config.require_invite)
        self.bus.publish(PasswordChanged(protected=password is not None))

    @property
    def port(self) -> int | None:
        """The bound port (differs from the config when it asked for port 0)."""
        return self._httpd.server_address[1] if self._httpd else None

    def start(self, config: ShareConfig) -> None:
        if self.running:
            raise ServerStartError("Server is already running")
        chat, identity, routes = None, None, None
        if config.chat_dir is not None:
            try:
                chat = ChatService(config.chat_dir)
                identity = load_identity(config.chat_dir / "tls", discover_ips())
            except (OSError, ValueError, sqlite3.Error) as e:
                if chat is not None:
                    chat.close()
                raise ServerStartError(f"Cannot use the messenger folder {config.chat_dir}: {e}") from e
            routes = ChatRoutes(chat, config, self.bus)
        try:
            httpd = _HTTPServer(
                (config.host, config.port),
                make_handler(config, self.bus, self.gate, routes),
                identity.context if identity else None,
            )
        except OSError as e:
            if chat is not None:
                chat.close()
            raise ServerStartError(f"Cannot listen on port {config.port}: {e.strerror or e}") from e

        if config.password is not None:
            self.gate.set_password(config.password, config.require_invite)
        self._httpd, self._config = httpd, config
        self._chat, self._identity = chat, identity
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
        chat, self._chat, self._identity = self._chat, None, None
        if chat is not None:
            chat.close()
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
                https = self._identity is not None
                url = self._tunnel.start(port, https=True) if https else self._tunnel.start(port)
            except TunnelError as e:
                self.bus.publish(TunnelStatus("failed", detail=str(e)))
                return
            if not self.gate.active:  # the password was removed while ngrok was starting
                self._tunnel.stop()
                self.bus.publish(TunnelStatus("failed", detail="the password was removed"))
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

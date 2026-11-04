from __future__ import annotations

import sys
import threading
from http.server import ThreadingHTTPServer

from .config import ShareConfig
from .errors import ServerStartError
from .events import EventBus, ServerStarted, ServerStopped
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

    def __init__(self, bus: EventBus | None = None) -> None:
        self.bus = bus or EventBus()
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

    def stop(self) -> None:
        if self._httpd is None:
            return
        httpd, thread = self._httpd, self._thread
        self._httpd = self._thread = self._config = None
        httpd.shutdown()
        httpd.server_close()
        if thread is not None:
            thread.join(timeout=2)
        self.bus.publish(ServerStopped())

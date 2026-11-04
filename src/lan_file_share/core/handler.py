"""HTTP request handling: directory listings, downloads and streamed uploads."""

from __future__ import annotations

import email.message
import os
import urllib.parse
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler
from pathlib import Path

from .config import ShareConfig
from .events import EventBus, FileReceived, RequestServed, UploadRejected
from .multipart import MultipartError, MultipartParser, PartHeaders
from .paths import resolve_within, sanitize_filename
from .uploads import UploadSink
from .web.templates import ListingEntry, render_listing

_CHUNK = 64 * 1024


def boundary_from_content_type(value: str) -> str | None:
    message = email.message.Message()
    message["Content-Type"] = value
    if message.get_content_type() != "multipart/form-data":
        return None
    return message.get_boundary()


def make_handler(config: ShareConfig, bus: EventBus) -> type[SimpleHTTPRequestHandler]:
    """Build a request-handler class bound to one session's config and event bus."""

    class ShareRequestHandler(SimpleHTTPRequestHandler):
        server_version = "LANShare/1.0"

        def __init__(self, *args, **kwargs):
            super().__init__(*args, directory=str(config.root), **kwargs)

        def end_headers(self) -> None:
            self.send_header("Cache-Control", "no-store")
            super().end_headers()

        def log_message(self, format: str, *args) -> None:
            pass  # activity is reported through the event bus instead of stderr

        def log_request(self, code="-", size="-") -> None:
            try:
                status = int(code)
            except (TypeError, ValueError):
                return
            bus.publish(RequestServed(self.client_address[0], self.command or "", self.path, status))

        def _url_path(self) -> str:
            return urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)

        # ---- downloads / listings ----
        def list_directory(self, path):
            try:
                with os.scandir(path) as scan:
                    entries = [ListingEntry(e.name, e.is_dir(), _file_size(e)) for e in scan]
            except OSError:
                self.send_error(HTTPStatus.NOT_FOUND, "No permission to list directory")
                return None
            entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))

            body = render_listing(self._url_path(), entries, config.allow_upload)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return None

        # ---- uploads ----
        def _reject(self, status: HTTPStatus, reason: str) -> None:
            bus.publish(UploadRejected(self.client_address[0], reason))
            self.send_error(status, reason)

        def do_POST(self) -> None:
            if not config.allow_upload:
                return self._reject(HTTPStatus.FORBIDDEN, "Uploads are disabled")

            boundary = boundary_from_content_type(self.headers.get("Content-Type", ""))
            if boundary is None:
                return self._reject(HTTPStatus.BAD_REQUEST, "Expected multipart/form-data")

            try:
                length = int(self.headers["Content-Length"])
                if length < 0:
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                return self._reject(HTTPStatus.LENGTH_REQUIRED, "A valid Content-Length is required")
            if config.max_upload_bytes is not None and length > config.max_upload_bytes:
                return self._reject(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Upload exceeds the size limit")

            target = resolve_within(config.root, self._url_path())
            if target is None or not target.is_dir():
                return self._reject(HTTPStatus.NOT_FOUND, "Upload target not found")

            client = self.client_address[0]
            saved = 0

            def on_saved(path: Path, size: int) -> None:
                nonlocal saved
                saved += 1
                bus.publish(FileReceived(client, path, size))

            def on_part(headers: PartHeaders):
                if headers.filename is None:
                    return None  # an ordinary form field, not a file
                name = sanitize_filename(headers.filename)
                return UploadSink(target, name, on_saved) if name else None

            parser = MultipartParser(boundary, on_part)
            try:
                remaining = length
                while remaining:
                    chunk = self.rfile.read(min(_CHUNK, remaining))
                    if not chunk:
                        raise MultipartError("Connection closed mid-upload")
                    remaining -= len(chunk)
                    parser.feed(chunk)
                parser.finish()
            except MultipartError as e:
                parser.abort()
                return self._reject(HTTPStatus.BAD_REQUEST, str(e))
            except OSError:
                parser.abort()
                return self._reject(HTTPStatus.INTERNAL_SERVER_ERROR, "Could not save the file")

            if not saved:
                return self._reject(HTTPStatus.BAD_REQUEST, "No file found in upload")

            self.send_response(HTTPStatus.SEE_OTHER)
            # Re-anchor at "/" so a path like "//host" can't become a protocol-relative redirect.
            self.send_header("Location", "/" + self.path.lstrip("/"))
            self.send_header("Content-Length", "0")
            self.end_headers()

    return ShareRequestHandler


def _file_size(entry: os.DirEntry) -> int | None:
    try:
        return None if entry.is_dir() else entry.stat().st_size
    except OSError:
        return None

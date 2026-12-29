"""HTTP request handling: directory listings, downloads and streamed uploads."""

from __future__ import annotations

import email.message
import os
import urllib.parse
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import SimpleHTTPRequestHandler
from pathlib import Path

from .access import AccessGate
from .config import ShareConfig
from .events import DeviceConnected, EventBus, FileReceived, LoginFailed, RequestServed, UploadRejected
from .multipart import MultipartError, MultipartParser, PartHeaders
from .paths import is_within, resolve_within, sanitize_filename
from .uploads import UploadSink
from .web.templates import ListingEntry, render_listing, render_login

_CHUNK = 64 * 1024
_MAX_LOGIN_BODY = 8 * 1024
LOGIN_PATH = "/__login"


def boundary_from_content_type(value: str) -> str | None:
    message = email.message.Message()
    message["Content-Type"] = value
    if message.get_content_type() != "multipart/form-data":
        return None
    return message.get_boundary()


def make_handler(
    config: ShareConfig, bus: EventBus, gate: AccessGate | None = None
) -> type[SimpleHTTPRequestHandler]:
    """Build a request-handler class bound to one session's config, event bus and access gate."""
    gate = gate or AccessGate()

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
            bus.publish(RequestServed(self._client_ip(), self.command or "", self.path, status))

        def _client_ip(self) -> str:
            peer = self.client_address[0]
            headers = getattr(self, "headers", None)
            # A tunnel agent connects from this machine; trust its forwarded address only then.
            # The agent appends the real address, so only the last entry counts: a visitor can
            # invent the ones before it, and would get a fresh set of password guesses each time.
            if headers is not None and peer in ("127.0.0.1", "::1"):
                forwarded = ",".join(headers.get_all("X-Forwarded-For", []))
                return forwarded.rpartition(",")[2].strip() or peer
            return peer

        def _url_path(self) -> str:
            return urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)

        # ---- access control ----
        def _session_cookie(self) -> str | None:
            try:
                cookie = SimpleCookie(self.headers.get("Cookie", ""))
            except CookieError:
                return None
            morsel = cookie.get(AccessGate.COOKIE)
            return morsel.value if morsel is not None else None

        def _authorized(self) -> bool:
            """True if the request may proceed. Otherwise a response was already sent."""
            if not gate.active or gate.session_valid(self._session_cookie()):
                return True

            if not gate.requires_invite:
                self._send_html(HTTPStatus.OK, render_login(""))  # password-only: just ask for it
                return False

            query = urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query)
            invite = next((value for key, value in query if key == AccessGate.QUERY), None)
            if invite is not None and gate.invite_valid(invite):
                self._send_html(HTTPStatus.OK, render_login(invite))  # scanned the QR: ask for the password
            else:
                self.send_error(HTTPStatus.UNAUTHORIZED, "Scan the QR code shown in LAN Share to connect")
            return False

        def _send_html(self, status: HTTPStatus, body: bytes, headers: dict[str, str] | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _login(self) -> None:
            """POST /__login: invite + password in, session cookie out."""
            client = self._client_ip()
            try:
                length = int(self.headers.get("Content-Length", ""))
            except ValueError:
                length = -1
            if not 0 <= length <= _MAX_LOGIN_BODY:
                return self.send_error(HTTPStatus.BAD_REQUEST, "Invalid login request")
            form = urllib.parse.parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
            invite = (form.get("invite") or [""])[0]
            password = (form.get("password") or [""])[0]

            if gate.lockout_remaining(client):
                wait = gate.lockout_remaining(client)
                bus.publish(LoginFailed(client, "locked out"))
                return self._send_html(
                    HTTPStatus.TOO_MANY_REQUESTS,
                    render_login(invite, f"Too many wrong attempts. Try again in {wait} seconds."),
                )

            session, result = gate.login(client, invite, password)
            if session is None:
                bus.publish(LoginFailed(client, result.replace("_", " ")))
                if result == "bad_password":
                    return self._send_html(HTTPStatus.UNAUTHORIZED, render_login(invite, "Wrong password."))
                if result == "locked":
                    return self._send_html(
                        HTTPStatus.TOO_MANY_REQUESTS, render_login(invite, "Too many wrong attempts. Try later.")
                    )
                return self.send_error(HTTPStatus.UNAUTHORIZED, "This QR code has already been used or has expired")

            bus.publish(DeviceConnected(client))
            self.send_response(HTTPStatus.SEE_OTHER)
            self.send_header("Set-Cookie", f"{AccessGate.COOKIE}={session}; Path=/; HttpOnly; SameSite=Lax")
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            if self._authorized():
                super().do_GET()

        def do_HEAD(self) -> None:
            if self._authorized():
                super().do_HEAD()

        # ---- downloads / listings ----
        def send_head(self):
            """Refuse anything that a symlink would take out of the shared folder."""
            path = Path(self.translate_path(self.path))
            candidates = [path]
            if path.is_dir():  # the base class serves an index page instead of the listing
                candidates += [path / name for name in ("index.html", "index.htm")]
            if not all(is_within(config.root, candidate) for candidate in candidates):
                self.send_error(HTTPStatus.NOT_FOUND, "File not found")
                return None
            return super().send_head()

        def list_directory(self, path):
            try:
                with os.scandir(path) as scan:
                    entries = [
                        ListingEntry(e.name, e.is_dir(), _file_size(e))
                        for e in scan
                        if not e.is_symlink() or is_within(config.root, Path(e.path))
                    ]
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
            bus.publish(UploadRejected(self._client_ip(), reason))
            self.send_error(status, reason)

        def do_POST(self) -> None:
            if gate.active and self._url_path() == LOGIN_PATH:
                return self._login()
            if not self._authorized():
                return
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

            client = self._client_ip()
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

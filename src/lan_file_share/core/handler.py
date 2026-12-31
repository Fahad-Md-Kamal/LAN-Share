"""HTTP request handling: directory listings, downloads and streamed uploads."""

from __future__ import annotations

import email.message
import mimetypes
import os
import shutil
import urllib.parse
from collections.abc import Callable
from http import HTTPStatus
from http.cookies import CookieError, SimpleCookie
from http.server import SimpleHTTPRequestHandler
from pathlib import Path

from .access import AccessGate
from .chat import ChatRoutes
from .chat.routes import API_PREFIX
from .config import ShareConfig
from .errors import UploadError
from .events import DeviceConnected, EventBus, FileReceived, LoginFailed, RequestServed, UploadRejected
from .multipart import MultipartError, MultipartParser, PartHeaders
from .paths import is_shareable, is_within, resolve_within, sanitize_filename
from .uploads import UploadSink
from .web.assets import ASSETS, load_asset
from .web.templates import ListingEntry, render_listing, render_login

_CHUNK = 64 * 1024
_MAX_LOGIN_BODY = 8 * 1024
LOGIN_PATH = "/__login"
FOLDER_PREFIX = "/files"  # where the shared folder lives while the messenger is the home page
_MAX_FILES_PER_UPLOAD = 100
_DISK_RESERVE = 1024**3  # uploads never take the last GB of the host's disk
_DISK_CHECK_EVERY = 16 * 1024 * 1024
_CHAT_PAGE_POLICY = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
)


def boundary_from_content_type(value: str) -> str | None:
    message = email.message.Message()
    message["Content-Type"] = value
    if message.get_content_type() != "multipart/form-data":
        return None
    return message.get_boundary()


def make_handler(
    config: ShareConfig, bus: EventBus, gate: AccessGate | None = None, chat: ChatRoutes | None = None
) -> type[SimpleHTTPRequestHandler]:
    """Build a request-handler class bound to one session's config, event bus and access gate.
    With `chat`, the messenger is the home page and the folder (if any) moves to /files/."""
    gate = gate or AccessGate()

    class ShareRequestHandler(SimpleHTTPRequestHandler):
        server_version = "LANShare/1.0"
        sys_version = ""  # don't advertise the Python version
        timeout = 120  # seconds a silent connection may occupy a thread

        def __init__(self, *args, **kwargs):
            self.extra_headers: dict[str, str] = {}
            self._sandbox = False
            # Without a folder nothing below ever reaches the file-serving code of the base class.
            super().__init__(*args, directory=str(config.root or os.devnull), **kwargs)

        def end_headers(self) -> None:
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            if self._sandbox:
                self.send_header("Content-Security-Policy", "sandbox")
            super().end_headers()

        def log_message(self, format: str, *args) -> None:
            pass  # activity is reported through the event bus instead of stderr

        def log_request(self, code="-", size="-") -> None:
            try:
                status = int(code)
            except (TypeError, ValueError):
                return
            bus.publish(RequestServed(self.client_ip(), self.command or "", self.path, status))

        def client_ip(self) -> str:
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
        def cookie(self, name: str) -> str | None:
            try:
                cookie = SimpleCookie(self.headers.get("Cookie", ""))
            except CookieError:
                return None
            morsel = cookie.get(name)
            return morsel.value if morsel is not None else None

        def session_ok(self) -> bool:
            return not gate.active or gate.session_valid(self.cookie(AccessGate.COOKIE))

        def _authorized(self) -> bool:
            """True if the request may proceed. Otherwise a response was already sent."""
            if self.session_ok():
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
            self.send_body(status, "text/html; charset=utf-8", body, headers)

        def send_body(
            self, status: HTTPStatus, content_type: str, body: bytes, headers: dict[str, str] | None = None
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            for name, value in {**self.extra_headers, **(headers or {})}.items():
                self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(body)

        def _login(self) -> None:
            """POST /__login: invite + password in, session cookie out."""
            client = self.client_ip()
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
            secure = "; Secure" if config.messenger else ""
            self.send_header("Set-Cookie", f"{AccessGate.COOKIE}={session}; Path=/; HttpOnly; SameSite=Lax{secure}")
            self.send_header("Location", "/")
            self.send_header("Content-Length", "0")
            self.end_headers()

        def do_GET(self) -> None:
            if chat is not None and self._url_path().startswith(API_PREFIX):
                chat.dispatch(self, self._url_path())  # answers 401 as JSON instead of a login page
            elif self._authorized() and not self._messenger_page():
                super().do_GET()

        def do_HEAD(self) -> None:
            if self._authorized() and not self._messenger_page():
                super().do_HEAD()

        # ---- messenger ----
        def _messenger_page(self) -> bool:
            """Answer everything outside the shared folder. False: it's a folder request."""
            if chat is None:
                return False
            path = self._url_path()
            if path in ASSETS:
                body, content_type = load_asset(path)
                self.send_body(HTTPStatus.OK, content_type, body, {"Content-Security-Policy": _CHAT_PAGE_POLICY})
                return True
            if self._in_folder(path):
                return False
            self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            return True

        def _in_folder(self, path: str) -> bool:
            """Is this (unquoted) URL path about the shared folder?"""
            if config.root is None:
                return False
            return chat is None or path == FOLDER_PREFIX or path.startswith(FOLDER_PREFIX + "/")

        def _folder_path(self) -> str:
            """URL path relative to the shared folder, starting with "/"."""
            path = self._url_path()
            return path if chat is None else path.removeprefix(FOLDER_PREFIX) or "/"

        def translate_path(self, path: str) -> str:
            return super().translate_path(path if chat is None else path.removeprefix(FOLDER_PREFIX))

        def _shareable(self, path: Path) -> bool:
            if config.root is None or not is_shareable(config.root, path):
                return False
            # Never hand out the messenger's own data, even if it lies inside the shared folder.
            return config.chat_dir is None or not is_within(config.chat_dir, path)

        # ---- downloads / listings ----
        def send_head(self):
            """Refuse hidden files and anything a symlink would take out of the shared folder."""
            path = Path(self.translate_path(self.path))
            candidates = [path]
            if path.is_dir():  # the base class serves an index page instead of the listing
                candidates += [path / name for name in ("index.html", "index.htm")]
            if not all(self._shareable(candidate) for candidate in candidates):
                self.send_error(HTTPStatus.NOT_FOUND, "File not found")
                return None
            # A web page someone put in the folder must not run scripts with the reader's chat login.
            # (PDFs can't do that, and browsers refuse to show them sandboxed.)
            is_pdf = path.is_file() and mimetypes.guess_type(path.name)[0] == "application/pdf"
            self._sandbox = chat is not None and not is_pdf
            return super().send_head()

        def list_directory(self, path):
            self._sandbox = False  # our own page, which needs its upload script
            try:
                with os.scandir(path) as scan:
                    entries = [
                        ListingEntry(e.name, e.is_dir(), _file_size(e))
                        for e in scan
                        if self._shareable(Path(e.path))
                    ]
            except OSError:
                self.send_error(HTTPStatus.NOT_FOUND, "No permission to list directory")
                return None
            entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))

            back_to_chat = "/" if chat is not None else None
            body = render_listing(self._folder_path(), entries, config.allow_upload, back_to_chat)
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return None

        # ---- uploads ----
        def _reject(self, status: HTTPStatus, reason: str) -> None:
            self.report_rejected(reason)
            self.send_error(status, reason)

        def report_rejected(self, reason: str) -> None:
            bus.publish(UploadRejected(self.client_ip(), reason))

        def do_POST(self) -> None:
            if gate.active and self._url_path() == LOGIN_PATH:
                return self._login()
            if chat is not None and self._url_path().startswith(API_PREFIX):
                return chat.dispatch(self, self._url_path())
            if not self._authorized():
                return
            if not self._in_folder(self._url_path()):
                return self.send_error(HTTPStatus.NOT_FOUND, "Not found")
            if not config.allow_upload:
                return self._reject(HTTPStatus.FORBIDDEN, "Uploads are disabled")

            target = resolve_within(config.root, self._folder_path())
            if target is None or not target.is_dir() or not self._shareable(target):
                return self._reject(HTTPStatus.NOT_FOUND, "Upload target not found")

            client = self.client_ip()

            def make_sink(raw_name: str) -> UploadSink | None:
                name = sanitize_filename(raw_name)
                # No hidden files: a visitor must not be able to plant a `.bashrc` or `.env`.
                name = name.lstrip(".").strip() if name else None
                if not name:
                    return None
                return UploadSink(target, name, lambda path, size: bus.publish(FileReceived(client, path, size)))

            try:
                self.receive_files(target, make_sink)
            except UploadError as e:
                return self._reject(HTTPStatus(e.status), e.reason)

            self.send_response(HTTPStatus.SEE_OTHER)
            # Re-anchor at "/" so a path like "//host" can't become a protocol-relative redirect.
            self.send_header("Location", "/" + self.path.lstrip("/"))
            self.send_header("Content-Length", "0")
            self.end_headers()

        def receive_files(self, directory: Path, make_sink: Callable[[str], UploadSink | None]) -> None:
            """Stream the files of a multipart body into sinks. `make_sink` gets the client's filename
            and may return None to skip that file. Raises UploadError."""
            boundary = boundary_from_content_type(self.headers.get("Content-Type", ""))
            if boundary is None:
                raise UploadError(HTTPStatus.BAD_REQUEST, "Expected multipart/form-data")
            try:
                length = int(self.headers["Content-Length"])
                if length < 0:
                    raise ValueError
            except (KeyError, TypeError, ValueError):
                raise UploadError(HTTPStatus.LENGTH_REQUIRED, "A valid Content-Length is required") from None
            if config.max_upload_bytes is not None and length > config.max_upload_bytes:
                raise UploadError(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Upload exceeds the size limit")
            _require_disk_space(directory, length)

            files = 0

            def on_part(headers: PartHeaders) -> UploadSink | None:
                nonlocal files
                if headers.filename is None:
                    return None  # an ordinary form field, not a file
                if files >= _MAX_FILES_PER_UPLOAD:
                    raise UploadError(HTTPStatus.BAD_REQUEST, "Too many files at once")
                sink = make_sink(headers.filename)
                files += sink is not None
                return sink

            parser = MultipartParser(boundary, on_part)
            try:
                remaining, unchecked = length, 0
                while remaining:
                    chunk = self.rfile.read(min(_CHUNK, remaining))
                    if not chunk:
                        raise MultipartError("Connection closed mid-upload")
                    remaining -= len(chunk)
                    unchecked += len(chunk)
                    if unchecked >= _DISK_CHECK_EVERY:  # other uploads may be filling the disk too
                        unchecked = 0
                        _require_disk_space(directory, 0)
                    parser.feed(chunk)
                parser.finish()
            except MultipartError as e:
                raise UploadError(HTTPStatus.BAD_REQUEST, str(e)) from e
            except OSError as e:
                raise UploadError(HTTPStatus.INTERNAL_SERVER_ERROR, "Could not save the file") from e
            finally:
                parser.abort()  # discards a half-received file; does nothing after success

            if not files:
                raise UploadError(HTTPStatus.BAD_REQUEST, "No file found in upload")

    return ShareRequestHandler


def _file_size(entry: os.DirEntry) -> int | None:
    try:
        return None if entry.is_dir() else entry.stat().st_size
    except OSError:
        return None


def _require_disk_space(directory: Path, needed: int) -> None:
    try:
        free = shutil.disk_usage(directory).free
    except OSError as e:
        raise UploadError(HTTPStatus.INTERNAL_SERVER_ERROR, "Could not save the file") from e
    if free - needed < _DISK_RESERVE:
        raise UploadError(HTTPStatus.INSUFFICIENT_STORAGE, "The host PC is low on disk space")

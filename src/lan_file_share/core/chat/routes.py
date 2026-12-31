"""HTTP API of the messenger, under /api/. Translates requests into ChatService calls.

Everything answers JSON except /api/events (a server-sent event stream) and /api/files/<message>.
"""

from __future__ import annotations

import json
import re
import secrets
import shutil
import sqlite3
import urllib.parse
from http import HTTPStatus
from pathlib import Path
from typing import Any

from ..config import ShareConfig
from ..errors import UploadError
from ..events import EventBus, UserJoined
from ..paths import sanitize_filename
from ..uploads import UploadSink
from .service import ChatError, ChatService

ShareRequestHandler = Any  # the class built by core/handler.py's make_handler()

API_PREFIX = "/api/"
IDENTITY_COOKIE = "lanshare_identity"
_YEAR = 365 * 24 * 3600
_MAX_JSON = 64 * 1024
_HEARTBEAT_SECONDS = 15.0
# Shown inline in the chat. Everything else is only ever offered as a download, so an uploaded
# HTML or SVG file can't run scripts with the reader's login.
_INLINE_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".webp": "image/webp",
}


class ChatRoutes:
    def __init__(self, service: ChatService, config: ShareConfig, bus: EventBus) -> None:
        self._service = service
        self._config = config
        self._bus = bus

    def dispatch(self, h: ShareRequestHandler, path: str) -> None:
        try:
            if not h.session_ok():
                raise ChatError(HTTPStatus.UNAUTHORIZED, "Log in first")
            if h.command == "POST":
                # A custom header can't be sent by a form on another website (CSRF protection).
                if h.headers.get("X-LAN-Share") != "1":
                    raise ChatError(HTTPStatus.FORBIDDEN, "Missing request header")
                result = self._post(h, path)
                self._json(h, HTTPStatus.OK, result)
            else:
                self._get(h, path)
        except ChatError as e:
            self._json(h, e.status, {"error": str(e)})
        except UploadError as e:
            h.report_rejected(e.reason)
            self._json(h, e.status, {"error": e.reason})
        except sqlite3.Error:
            self._json(h, HTTPStatus.SERVICE_UNAVAILABLE, {"error": "The chat storage is unavailable"})

    # ---- helpers ----
    def _json(self, h: ShareRequestHandler, status: HTTPStatus, data: dict, headers: dict | None = None) -> None:
        body = json.dumps(data).encode()
        h.send_body(status, "application/json", body, headers)

    def _read_json(self, h: ShareRequestHandler) -> dict:
        try:
            length = int(h.headers.get("Content-Length", ""))
        except ValueError:
            length = -1
        if not 0 <= length <= _MAX_JSON:
            raise ChatError(HTTPStatus.BAD_REQUEST, "Invalid request")
        try:
            data = json.loads(h.rfile.read(length))
        except (ValueError, RecursionError):
            data = None
        if not isinstance(data, dict):
            raise ChatError(HTTPStatus.BAD_REQUEST, "Invalid request")
        return data

    def _user(self, h: ShareRequestHandler) -> int:
        user_id = self._service.user_id_for(h.cookie(IDENTITY_COOKIE))
        if user_id is None:
            raise ChatError(HTTPStatus.FORBIDDEN, "Join first")
        return user_id

    # ---- GET ----
    def _get(self, h: ShareRequestHandler, path: str) -> None:
        if path == "/api/state":
            state = self._service.state(h.cookie(IDENTITY_COOKIE) or "")
            state["folder"] = self._config.root is not None
            state["max_upload"] = self._config.max_upload_bytes
            return self._json(h, HTTPStatus.OK, state)

        user_id = self._user(h)
        if path == "/api/events":
            return self._stream(h, user_id)
        if match := re.fullmatch(r"/api/chats/([0-9]{1,15})/messages", path):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(h.path).query)
            before = (query.get("before") or [""])[0]
            if before and not re.fullmatch(r"[0-9]{1,15}", before):
                raise ChatError(HTTPStatus.BAD_REQUEST, "Invalid request")
            messages = self._service.history(user_id, int(match[1]), int(before) if before else None)
            return self._json(h, HTTPStatus.OK, {"messages": messages})
        if match := re.fullmatch(r"/api/files/([0-9]{1,15})", path):
            return self._send_file(h, *self._service.file_for(user_id, int(match[1])))
        raise ChatError(HTTPStatus.NOT_FOUND, "Not found")

    def _send_file(self, h: ShareRequestHandler, path: Path, name: str) -> None:
        try:
            source = open(path, "rb")
        except OSError:
            raise ChatError(HTTPStatus.NOT_FOUND, "The file is no longer on the host PC") from None
        with source:
            size = path.stat().st_size
            inline_type = _INLINE_TYPES.get(Path(name).suffix.lower())
            h.send_response(HTTPStatus.OK)
            h.send_header("Content-Type", inline_type or "application/octet-stream")
            h.send_header("Content-Length", str(size))
            disposition = "inline" if inline_type else "attachment"
            quoted = urllib.parse.quote(name, safe="", errors="replace")
            h.send_header("Content-Disposition", f"{disposition}; filename*=UTF-8''{quoted}")
            h.send_header("Content-Security-Policy", "sandbox; default-src 'none'")
            h.end_headers()
            shutil.copyfileobj(source, h.wfile)

    def _stream(self, h: ShareRequestHandler, user_id: int) -> None:
        # Register before answering: the browser loads its state once the stream is open,
        # so nothing can slip through between the two.
        connection = self._service.connect(user_id)
        try:
            h.send_response(HTTPStatus.OK)
            h.send_header("Content-Type", "text/event-stream; charset=utf-8")
            h.end_headers()
            h.wfile.write(b": connected\n\n")
            while True:
                event = connection.get(_HEARTBEAT_SECONDS)
                # Checked every time, so changing the password also cuts off open tabs.
                if connection.closed.is_set() or not h.session_ok():
                    break
                h.wfile.write(b": ping\n\n" if event is None else f"data: {json.dumps(event)}\n\n".encode())
        except OSError:
            pass  # the browser went away
        finally:
            self._service.disconnect(connection)

    # ---- POST ----
    def _post(self, h: ShareRequestHandler, path: str) -> dict:
        if match := re.fullmatch(r"/api/chats/([0-9]{1,15})/files", path):
            return self._receive_files(h, self._user(h), int(match[1]))

        data = self._read_json(h)
        if path == "/api/join":
            return self._join(h, data)

        user_id = self._user(h)
        if match := re.fullmatch(r"/api/chats/([0-9]{1,15})/read", path):
            self._service.mark_read(user_id, int(match[1]), data.get("message"))
            return {}
        self._service.throttle(user_id)
        if path == "/api/direct":
            return {"chat": self._service.open_direct(user_id, data.get("user"))}
        if path == "/api/groups":
            return {"chat": self._service.create_group(user_id, data.get("name"), data.get("members"))}
        if match := re.fullmatch(r"/api/chats/([0-9]{1,15})/(messages|members|leave)", path):
            chat_id = int(match[1])
            if match[2] == "messages":
                return {"message": self._service.send_text(user_id, chat_id, data.get("text"))}
            if match[2] == "members":
                self._service.add_to_group(user_id, chat_id, data.get("members"))
            else:
                self._service.leave_group(user_id, chat_id)
            return {}
        raise ChatError(HTTPStatus.NOT_FOUND, "Not found")

    def _join(self, h: ShareRequestHandler, data: dict) -> dict:
        _, name, token = self._service.join(data.get("name"), data.get("code"))
        self._bus.publish(UserJoined(h.client_ip(), name))
        h.extra_headers["Set-Cookie"] = (
            f"{IDENTITY_COOKIE}={token}; Path=/; Max-Age={_YEAR}; HttpOnly; SameSite=Lax; Secure"
        )
        return {}

    def _receive_files(self, h: ShareRequestHandler, user_id: int, chat_id: int) -> dict:
        self._service.throttle(user_id)
        self._service.require_member(user_id, chat_id)

        def make_sink(raw_name: str) -> UploadSink | None:
            name = sanitize_filename(raw_name)
            if name is None:
                return None

            def on_saved(path: Path, size: int) -> None:
                try:
                    self._service.send_file(user_id, chat_id, name, path.name, size)
                except Exception:
                    path.unlink(missing_ok=True)  # e.g. they left the group meanwhile
                    raise

            # Stored under a random name without extension: nothing on the host can mistake it
            # for something to open or run. The real name lives in the database.
            return UploadSink(self._service.files, secrets.token_hex(16), on_saved)

        h.receive_files(self._service.files, make_sink)
        return {}
